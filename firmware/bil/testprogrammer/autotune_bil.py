"""Autotune af bilens regulering: maaler motorerne (MIN, KF, KP, KI) og
afproever LKP og LKD paa linjen. Resultatet gemmes i tuning.txt, som main.py
indlaeser ved start.

Koer med F5 i Thonny med bilen paa en lige linje.
"""
from machine import Pin, PWM
import time

PPC = 26.7
FART, DREJFART, LMAKS, I_MAKS, BREMSE_MS = 250, 160, 0.5, 40, 150
TRIN = (20, 30, 40, 55)
TRIN_MS = 700
LINJE_CM, SPRING_CM, TABT_CM, VEND_MAKS_CM = 50, 12, 6, 75
VEND_MIN_CM = 35
LKP_PROEV = (0.15, 0.2, 0.25, 0.35)
LKD_PROEV = (0.0, 0.03, 0.06)
VAEGT_SKIFT = 0.02

VENDINGER = []
P = {'MIN_V': 20, 'MIN_H': 20, 'KF_V': 0.05, 'KF_H': 0.05, 'KP': 0.05, 'KI': 0.25,
     'LKP': 0.25, 'LKD': 0.03}


class Hjul:
    def __init__(self, in1, in2, enc, omvendt, navn):
        self.a = PWM(Pin(in1), freq=1000, duty_u16=0)
        self.b = PWM(Pin(in2), freq=1000, duty_u16=0)
        self.omv, self.navn = omvendt, navn
        self.n = self.sidst = 0
        self.pps = self.i = self.boost = 0.0
        self.maal = 0
        self.enc = Pin(enc, Pin.IN)
        self.enc.irq(trigger=Pin.IRQ_RISING, handler=self._puls)

    def _puls(self, p):
        self.n += 1

    def maal_fart(self, dt):
        n = self.n
        self.pps += ((n - self.sidst) * 1000 / dt - self.pps) * 0.4
        self.sidst = n

    def pwm(self, p):
        if self.omv:
            p = -p
        d = int(min(100, abs(p)) * 655)
        self.a.duty_u16(d if p > 0 else 0)
        self.b.duty_u16(d if p < 0 else 0)

    def reguler(self, dt):
        if self.maal == 0:
            self.i = self.boost = 0.0
            return
        m = abs(self.maal)
        fejl = m - self.pps
        if abs(fejl) < 0.3 * m:
            self.i = max(-I_MAKS, min(I_MAKS, self.i + P['KI'] * fejl * dt / 1000))
        if self.pps < 0.15 * m:
            self.boost = min(30.0, self.boost + 40 * dt / 1000)
        else:
            self.boost = max(0.0, self.boost - 120 * dt / 1000)
        duty = P['MIN_' + self.navn] + P['KF_' + self.navn] * m + P['KP'] * fejl + self.i + self.boost
        duty = max(0.0, min(100.0, duty))
        self.pwm(duty if self.maal > 0 else -duty)

    def bremse(self):
        self.maal = 0
        self.i = self.boost = 0.0
        self.a.duty_u16(65535)
        self.b.duty_u16(65535)


V = Hjul(16, 17, 33, False, 'V')
H = Hjul(26, 27, 35, True, 'H')
IR = [Pin(g, Pin.IN) for g in (39, 34, 36)]
t_sidst = time.ticks_ms()


def ir():
    return tuple(p.value() == 0 for p in IR)


def afstand():
    return (V.n + H.n) / 2


def tik(regul=True):
    """Hvert 20. ms: maal farten og (hvis regul) reguler. Returnerer True, naar der er maalt."""
    global t_sidst
    nu = time.ticks_ms()
    dt = time.ticks_diff(nu, t_sidst)
    if dt < 20:
        return False
    t_sidst = nu
    for h in (V, H):
        h.maal_fart(dt)
        if regul:
            h.reguler(dt)
    return True


def stop():
    V.bremse()
    H.bremse()
    slut = time.ticks_add(time.ticks_ms(), BREMSE_MS)
    while time.ticks_diff(slut, time.ticks_ms()) > 0:
        tik(False)
    V.pwm(0)
    H.pwm(0)
    slut = time.ticks_add(time.ticks_ms(), 400)
    while time.ticks_diff(slut, time.ticks_ms()) > 0:
        tik(False)


def trin(duty):
    """Aaben sloejfe: duty paa begge hjul i TRIN_MS. Returnerer {navn: (slutfart, tau_s)}."""
    V.pwm(duty)
    H.pwm(duty)
    t0 = time.ticks_ms()
    spor = {'V': [], 'H': []}
    while time.ticks_diff(time.ticks_ms(), t0) < TRIN_MS:
        if tik(False):
            t = time.ticks_diff(time.ticks_ms(), t0) / 1000
            spor['V'].append((t, V.pps))
            spor['H'].append((t, H.pps))
    stop()
    ud = {}
    for navn, s in spor.items():
        hale = [p for t, p in s if t > TRIN_MS / 1000 - 0.3]
        slut = sum(hale) / max(1, len(hale))
        tau = None
        if slut > 30:
            for t, p in s:
                if p >= 0.63 * slut:
                    tau = t
                    break
        ud[navn] = (slut, tau)
    return ud


def motortest():
    print('\n=== DEL 1: motorerne ===')
    print('duty   V frem  V bak   H frem  H bak   (pulser/s)')
    data = {'V': [], 'H': []}
    taus = []
    for duty in TRIN:
        frem = trin(duty)
        bak = trin(-duty)
        print('%3d %%  %6d  %6d   %6d  %6d' % (duty, frem['V'][0], bak['V'][0], frem['H'][0], bak['H'][0]))
        for navn in 'VH':
            fart = (frem[navn][0] + bak[navn][0]) / 2
            data[navn].append((duty, fart))
            taus += [x[navn][1] for x in (frem, bak) if x[navn][1]]
    for navn in 'VH':
        pkt = [(d, f) for d, f in data[navn] if f > 30]
        if len(pkt) < 2:
            print('FEJL: %s hjul drejede naesten ikke. Sidder Gen 3 i?' % navn)
            return False
        n = len(pkt)
        mx = sum(d for d, f in pkt) / n
        my = sum(f for d, f in pkt) / n
        k = sum((d - mx) * (f - my) for d, f in pkt) / sum((d - mx) ** 2 for d, f in pkt)
        d0 = mx - my / k
        P['MIN_' + navn] = round(max(0.0, d0), 1)
        P['KF_' + navn] = round(1 / k, 4)
        print('%s: doed zone %.1f %%, %.1f pulser/s pr. %%' % (navn, d0, k))
    taus.sort()
    tau = max(0.05, taus[len(taus) // 2]) if taus else 0.15
    k = (1 / P['KF_V'] + 1 / P['KF_H']) / 2
    P['KP'] = round(0.5 / k, 4)
    P['KI'] = round(P['KP'] / (3 * tau), 3)
    print('tidskonstant %.2f s -> KP %.4f, KI %.3f' % (tau, P['KP'], P['KI']))
    return True


def bak(pulser):
    V.maal = H.maal = -FART
    start = afstand()
    while afstand() - start < pulser:
        tik()
    stop()


def fremkobling():
    """Ret KF pr. hjul, mens bilen KOERER: doed zone maales fra stilstand (statisk friktion), men
    i fart skal der mindre til. Koer 2 s med kun fremkobling (KP = KI = 0), maal farten i det
    sidste sekund, og flyt KF, saa fremkoblingen alene rammer FART. Hoejst 2 runder."""
    kp, ki = P['KP'], P['KI']
    P['KP'] = P['KI'] = 0
    for _ in range(2):
        start = afstand()
        V.maal = H.maal = FART
        t0 = time.ticks_ms()
        fra = None
        while time.ticks_diff(time.ticks_ms(), t0) < 2000:
            tik()
            if fra is None and time.ticks_diff(time.ticks_ms(), t0) >= 1000:
                fra = (time.ticks_ms(), V.n, H.n)
        ms = max(1, time.ticks_diff(time.ticks_ms(), fra[0]))
        fart = {'V': (V.n - fra[1]) * 1000 / ms, 'H': (H.n - fra[2]) * 1000 / ms}
        stop()
        print('fremkobling alene: V %d, H %d pulser/s (maal %d)' % (fart['V'], fart['H'], FART))
        for navn in 'VH':
            kf, d0 = P['KF_' + navn], P['MIN_' + navn]
            duty = d0 + kf * FART - (fart[navn] - FART) * kf
            P['KF_' + navn] = round(max(0.01, (duty - d0) / FART), 4)
        bak(afstand() - start)
        if all(abs(fart[n] - FART) < 0.05 * FART for n in 'VH'):
            break
    P['KP'], P['KI'] = kp, ki
    print('fremkobling rettet: KF_V %.4f, KF_H %.4f' % (P['KF_V'], P['KF_H']))


def fartkontrol():
    """Tjek fartreguleringen: 0 -> FART. Returnerer (oversving %, slutafvigelse %).
    Oversving = toppen over slutfarten. Slutafvigelse = slutfarten (sidste 300 ms) minus maalet."""
    start = afstand()
    V.maal = H.maal = FART
    t0 = time.ticks_ms()
    maks = 0
    inde = None
    hist = []
    spor = []
    while time.ticks_diff(time.ticks_ms(), t0) < 2000:
        if tik():
            t = time.ticks_diff(time.ticks_ms(), t0)
            hist.append((t, afstand()))
            while hist[0][0] < t - 200:
                hist.pop(0)
            if t >= 200:
                f = (hist[-1][1] - hist[0][1]) * 1000 / max(1, hist[-1][0] - hist[0][0])
                maks = max(maks, f)
                if inde is None and abs(f - FART) < 0.1 * FART:
                    inde = t
                if t // 100 > len(spor):
                    spor.append(int(f))
    stop()
    slut = sum(spor[-3:]) / max(1, len(spor[-3:]))
    oversving = max(0, (maks - max(slut, FART)) * 100 // FART)
    afvig = (slut - FART) * 100 // FART
    print('fartkontrol: KP %.4f KI %.3f: maal %d, top %d, slut %d -> oversving %d %%, slutafvigelse %d %%, '
          'inden for 10 %% efter %s ms' % (P['KP'], P['KI'], FART, maks, slut, oversving, afvig, inde))
    print('  fart (200 ms gennemsnit) hver 100 ms:', spor)
    bak(afstand() - start)
    return oversving, afvig


def linje(cm):
    """Foelg linjen cm med P['LKP'], P['LKD']. Returnerer (gns. |fejl|, sideskift pr. m) eller None."""
    start = afstand()
    e_f = side = 0.0
    sum_e = n = skift = tegn_f = 0
    tabt = None
    vl = vh = FART
    while afstand() - start < cm * PPC:
        v, c, h = ir()
        d = afstand() - start
        if v or c or h:
            tabt = None
            e = (-0.5 if c else -1.0) if v and not h else (0.5 if c else 1.0) if h and not v else 0.0
            if e:
                side = e
        else:
            if tabt is None:
                tabt = d
            elif d - tabt > TABT_CM * PPC:
                stop()
                return None
            e = 2.0 if side > 0 else -2.0 if side < 0 else 0.0
        if tik():
            if d > SPRING_CM * PPC:
                sum_e += abs(e)
                n += 1
                tegn = (e > 0) - (e < 0)
                if tegn and tegn_f and tegn != tegn_f:
                    skift += 1
                if tegn:
                    tegn_f = tegn
            styr = P['LKP'] * e + P['LKD'] * (e - e_f) * 10
            e_f = e
            g = 1.0 if abs(e) >= 2 else LMAKS
            langsom = d < SPRING_CM * PPC
            if langsom and abs(e) < 2:
                g = 0.8
            styr = max(-g, min(g, styr))
            f = FART * (0.6 if langsom else 1)
            vl, vh = f * (1 + styr), f * (1 - styr)
            V.maal, H.maal = vl, vh
        time.sleep_ms(1)
    stop()
    return sum_e / max(1, n), skift * 100 / (cm - SPRING_CM)


def vend(retning):
    """180 grader paa stedet, til midter-IR har forladt linjen og fundet den igen. En linje taeller
    foerst efter VEND_MIN_CM (eller 75 % af de vendinger, der allerede er maalt): IR-raekken svinger
    i en stor cirkel og kan ellers ramme en anden linje taet ved (set 23/11 med to parallelle)."""
    r = -1 if retning == 'V' else 1
    if VENDINGER:
        s = sorted(VENDINGER)
        mindst = 0.75 * s[len(s) // 2] * PPC
    else:
        mindst = VEND_MIN_CM * PPC
    start = afstand()
    forladt = False
    hvid = None
    while True:
        V.maal, H.maal = r * DREJFART, -r * DREJFART
        tik()
        c = ir()[1]
        d = afstand() - start
        if not forladt:
            if c:
                hvid = None
            elif hvid is None:
                hvid = d
            elif d - hvid > 0.4 * PPC:
                forladt = True
        elif c and d >= mindst:
            stop()
            VENDINGER.append(d / PPC)
            start = afstand()
            while not ir()[1] and afstand() - start < 8 * PPC:
                V.maal, H.maal = -r * 120, r * 120
                tik()
            stop()
            return True
        if d > VEND_MAKS_CM * PPC:
            stop()
            return False


def proev(lkp, lkd):
    P['LKP'], P['LKD'] = lkp, lkd
    res = []
    for retning in ('V', 'H'):
        r = linje(LINJE_CM)
        if r is None or not vend(retning):
            input('  bilen mistede linjen. Saet den paa linjen (samme retning) og tryk Enter ')
            return 99.0
        res.append(r)
    fejl = sum(r[0] for r in res) / 2
    skift = sum(r[1] for r in res) / 2
    point = fejl + VAEGT_SKIFT * skift
    print('  LKP %.2f  LKD %.2f:  gns. fejl %.3f  sideskift %.1f/m  ->  point %.3f' % (
        lkp, lkd, fejl, skift, point))
    return point


def linjetest():
    print('\n=== DEL 2: linjen (LKP foerst, saa LKD) ===')
    v, c, h = ir()
    if not c:
        input('Midter-IR ser ikke tapen. Saet bilen paa linjen igen og tryk Enter ')
        v, c, h = ir()
    if not c:
        print('Midter-IR ser IKKE tapen (V/M/H: %s %s %s). Linjedelen springes over, LKP/LKD gemmes ikke.' %
              tuple('SORT' if x else 'hvid' for x in (v, c, h)))
        print('Tjek IR-hoejden (2-3 mm fra linserne til gulvet) og dagslys, og koer autotune igen.')
        del P['LKP'], P['LKD']
        return
    a = [(proev(lkp, 0.03), lkp, 0.03) for lkp in LKP_PROEV]
    bedst = min(a)[1]
    b = [(proev(bedst, lkd), bedst, lkd) for lkd in LKD_PROEV]
    gentaget = [x[0] for x in a + b if x[1] == bedst and x[2] == 0.03]
    if min(a + b)[0] >= 5:
        print('INGEN linjeforsoeg lykkedes. LKP og LKD gemmes IKKE. Tjek IR-hoejde og dagslys.')
        del P['LKP'], P['LKD']
    elif max(gentaget) - min(gentaget) > 0.2:
        print('USTABILT: LKP %.2f / LKD 0.03 gav %.3f og %.3f point. LKP og LKD gemmes IKKE.' % (
            bedst, gentaget[0], gentaget[1]))
        print('Tjek at IR-sensorerne ikke roerer gulvet (ca. 3-5 mm fri), og koer autotune igen.')
        del P['LKP'], P['LKD']
    else:
        point, P['LKP'], P['LKD'] = min(a + b)
        print('bedst: LKP %.2f, LKD %.2f (%.3f point)' % (P['LKP'], P['LKD'], point))
    if VENDINGER:
        VENDINGER.sort()
        m = VENDINGER[len(VENDINGER) // 2]
        P['DREJ180_MAKS'] = int(1.4 * m + 0.5)
        P['DREJ90_MAKS'] = int(0.75 * m + 0.5)
        print('180 grader = %.0f cm hjulvej (sporvidde ca. %.0f cm) -> DREJ180_MAKS %d, DREJ90_MAKS %d' % (
            m, 2 * m / 3.1416, P['DREJ180_MAKS'], P['DREJ90_MAKS']))


def main():
    print('AUTOTUNE: del 1 motorerne (ca. 15 s), del 2 linjen (ca. 2 min). Ctrl+C stopper.')
    input('Bilen staar paa en lige linje, Gen 1 og Gen 3 sidder i. Tryk Enter for at starte ')
    try:
        if not motortest():
            return
        fremkobling()
        for runde in range(4):
            oversving, afvig = fartkontrol()
            if runde == 3:
                break
            if oversving > 15:
                P['KP'], P['KI'] = round(P['KP'] / 2, 4), round(P['KI'] / 2, 3)
                print('  oversving - halverer KP og KI og proever igen')
            elif abs(afvig) > 8:
                P['KI'] = round(P['KI'] * 2, 3)
                print('  slutfarten rammer ikke maalet - fordobler KI og proever igen')
            else:
                break
        linjetest()
        with open('tuning.txt', 'w') as f:
            for n in sorted(P):
                f.write('%s=%s\n' % (n, P[n]))
        print('\n=== GEMT i tuning.txt paa bilen ===')
        for n in sorted(P):
            print('  %s = %s' % (n, P[n]))
        print('main.py bruger dem ved naeste start. Slet tuning.txt for at gaa tilbage.')
    finally:
        V.pwm(0)
        H.pwm(0)


main()
