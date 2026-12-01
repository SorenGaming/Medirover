"""Encoder-afgoerelse: tester bilens to Hall-encodere og DHT11 i fem trin.

Koer med F5 i Thonny med hjulene loeftet, og foelg teksten i shell.
"""
from machine import Pin, PWM
import time

NAVN = ("V-A", "V-B", "H-A", "H-B", "DHT")
GPIO = (35, 32, 33, 25, 14)
MOTOR = {"V": (26, 27), "H": (16, 17)}
MOTOR_FART = 30
PAR = ("Encoder V (GPIO35/32)", "Encoder H (GPIO33/25)")

for g in (26, 27, 16, 17):
    Pin(g, Pin.OUT, value=0)


def enter(t):
    input("\n>>> %s\n    Tryk Enter, naar du er klar: " % t)


def drevet(g):
    """True = noget driver benet, False = det flyder, None = kan ikke maales (GPIO35)."""
    if g == 35:
        return None
    p = Pin(g, Pin.IN, Pin.PULL_UP)
    time.sleep_us(300)
    u = p.value()
    p.init(Pin.IN, Pin.PULL_DOWN)
    time.sleep_us(300)
    d = p.value()
    p.init(Pin.IN, None)
    return not (u == 1 and d == 0)


def optag(ms):
    """Laeser de 4 encoderben saa hurtigt som muligt i ms millisekunder."""
    f0, f1, f2, f3 = [Pin(g, Pin.IN).value for g in GPIO[:4]]
    skift = [0, 0, 0, 0]
    par = [[0, 0, 0], [0, 0, 0]]
    ind = [[0] * 4, [0] * 4]
    spor = [[], []]
    s0 = f0() << 3 | f1() << 2 | f2() << 1 | f3()
    start = (s0 >> 2, s0 & 3)
    n = 0
    t0 = time.ticks_ms()
    while True:
        s = f0() << 3 | f1() << 2 | f2() << 1 | f3()
        n += 1
        if s != s0:
            x = s ^ s0
            for i in range(4):
                if x >> (3 - i) & 1:
                    skift[i] += 1
            for k in (0, 1):
                xp = (x >> 2) if k == 0 else (x & 3)
                if xp:
                    sp = (s >> 2) if k == 0 else (s & 3)
                    par[k][0 if xp == 2 else (1 if xp == 1 else 2)] += 1
                    ind[k][sp] += 1
                    if len(spor[k]) < 30:
                        spor[k].append(sp)
            s0 = s
        if n & 255 == 0 and time.ticks_diff(time.ticks_ms(), t0) >= ms:
            break
    return {"n": n, "ms": ms, "skift": skift, "par": par, "ind": ind, "spor": spor, "start": start}


def tst(s):
    return "%d%d" % (s >> 1, s & 1)


def vurder(st, k):
    """Returnerer (kode, tekst) for encoder k i en optagelse."""
    a, b, ab = st["par"][k]
    tot = a + b + ab
    ind = st["ind"][k]
    if tot < 8:
        return "STILLE", "naesten ingen skift (%d)" % tot
    alle = sum(sum(p) for p in st["par"])
    pr_skift = st["n"] // max(1, alle)
    fordel = "naaet: 00 %d, 01 %d, 10 %d, 11 %d gange" % tuple(ind)
    hurtig = pr_skift < 4
    if ab > tot // 2:
        kode, txt = "SAMMEN", "A og B skifter SAMTIDIG i %d af %d skift" % (ab, tot)
    elif b < tot // 10:
        kode, txt = "B_DOED", "kun A skifter (A %d, B %d)" % (a, b)
    elif a < tot // 10:
        kode, txt = "A_DOED", "kun B skifter (A %d, B %d)" % (a, b)
    elif ab * 20 > tot:
        kode, txt = "SPRING", "%d af %d skift er ugyldige spring (A og B samtidig)" % (ab, tot)
    elif min(ind) * 100 < tot * 12:
        kode, txt = "MANGLER", "tilstand %s naas for sjaeldent" % tst(ind.index(min(ind)))
    else:
        kode, txt = "OK", "A og B skifter paa skift som de skal"
    txt += " | %s | %d maalinger pr. skift" % (fordel, pr_skift)
    if hurtig and kode != "OK":
        kode = "HURTIG"
        txt += " (FOR HURTIGT til at vurdere - stol paa haandtesten)"
    return kode, txt


def vis(st):
    print("    skift pr. ben: " + ", ".join("%s %d" % (NAVN[i], st["skift"][i]) for i in range(4)))
    for k in (0, 1):
        kode, txt = vurder(st, k)
        print("    %s: %-7s %s" % (PAR[k], kode, txt))
        if st["spor"][k]:
            print("      forloeb (A B): " + tst(st["start"][k]) + " > " + " ".join(tst(s) for s in st["spor"][k]))


print("=" * 64)
print("ENCODER-AFGOERELSE  (Bil 0.29)")
print("=" * 64)
print("\nTRIN 1: linjestatus (encoderne sat i, hjulene staar stille)")
t1 = {}
for i in range(5):
    d = drevet(GPIO[i])
    t1[i] = d
    print("    %-4s GPIO%-2d: %s" % (NAVN[i], GPIO[i],
          "kan ikke maales (ingen pull paa GPIO35)" if d is None else ("DREVET" if d else "FLYDER")))

enter("TRIN 2: hjulene skal vaere LOEFTET. Hver motor koerer 1,5 s.")
t2 = {}
for m in ("V", "H"):
    a, b = MOTOR[m]
    pa = PWM(Pin(a), freq=1000)
    pa.duty(MOTOR_FART * 1023 // 100)
    Pin(b, Pin.OUT, value=0)
    time.sleep_ms(300)
    st = optag(1500)
    pa.duty(0)
    pa.deinit()
    Pin(a, Pin.OUT, value=0)
    time.sleep_ms(700)
    t2[m] = st
    print("\n  Motor %s (GPIO%d) koerte %d %%:" % (m, a, MOTOR_FART))
    vis(st)
for m, k in (("V", 0), ("H", 1)):
    sk = t2[m]["skift"]
    egen, anden = sk[2 * k] + sk[2 * k + 1], sk[2 - 2 * k] + sk[3 - 2 * k]
    if anden > egen and anden > 20:
        print("  OBS: motor %s faar %s til at skifte, ikke sin egen -> stik/ledninger er byttet." % (m, PAR[1 - k]))

haand = [None, None]
for runde in (1, 2):
    enter("TRIN 3.%d: drej ET hjul (det andet end sidst) LANGSOMT frem og tilbage i 8 s, "
          "fx en halv omgang pr. sekund. Start lige efter Enter." % runde)
    st = optag(8000)
    sk = st["skift"]
    k = 0 if sk[0] + sk[1] >= sk[2] + sk[3] else 1
    print("\n  Haanddrejning %d: det var %s, der bevaegede sig." % (runde, PAR[k]))
    vis(st)
    if sk[2 - 2 * k] + sk[3 - 2 * k] > 20:
        print("  OBS: den anden encoder skiftede ogsaa (%d skift), selvom dens hjul stod stille."
              % (sk[2 - 2 * k] + sk[3 - 2 * k]))
    if haand[k] is None:
        haand[k] = st
    else:
        print("  (Samme hjul som foer - jeg bruger den runde med flest skift.)")
        if sum(st["par"][k]) > sum(haand[k]["par"][k]):
            haand[k] = st

enter("TRIN 4: tag BEGGE encoderstik UD af printet (strommen maa gerne vaere taendt).")
print("\nTRIN 4: uden encodere")
t4 = {}
for i in range(5):
    t4[i] = drevet(GPIO[i])
    print("    %-4s GPIO%-2d: %s" % (NAVN[i], GPIO[i],
          "kan ikke maales" if t4[i] is None else (("drevet (forventet: %s)" % ("15k til GND" if i < 4 else "DHT11-modulets pull-up"))
          if t4[i] else "FLYDER (%s)" % ("15k eller bro mangler" if i < 4 else "DHT11 uden 3,3 V"))))
kob = []
for i in range(1, 5):
    ud = Pin(GPIO[i], Pin.OUT, value=0)
    for j in range(5):
        if j == i:
            continue
        folger = 0
        for r in range(3):
            for v in (0, 1):
                ud.value(v)
                if GPIO[j] == 35:
                    p = Pin(35, Pin.IN)
                else:
                    p = Pin(GPIO[j], Pin.IN, Pin.PULL_UP if v == 0 else Pin.PULL_DOWN)
                time.sleep_us(500)
                if p.value() == v:
                    folger += 1
                p.init(Pin.IN, None) if GPIO[j] != 35 else None
        if folger == 6:
            kob.append((i, j))
    ud.init(Pin.IN, None)
fundet = set()
for i, j in kob:
    nok = (min(i, j), max(i, j))
    if nok not in fundet:
        fundet.add(nok)
        print("    FORBUNDET: %s (GPIO%d) og %s (GPIO%d)" % (NAVN[nok[0]], GPIO[nok[0]], NAVN[nok[1]], GPIO[nok[1]]))
if not fundet:
    print("    Ingen ben er forbundet med hinanden paa printet.")

enter("TRIN 5: saet begge encoderstik i igen.")
print("\nTRIN 5: DHT11")
dht_ok = False
try:
    import dht
    s = dht.DHT11(Pin(14))
    for r in range(3):
        try:
            time.sleep_ms(1200)
            s.measure()
            print("    DHT11 OK: %d C, %d %%" % (s.temperature(), s.humidity()))
            dht_ok = True
            break
        except OSError as e:
            print("    DHT11 forsoeg %d: %s" % (r + 1, e))
except ImportError:
    print("    dht-modulet findes ikke")

print("\n" + "=" * 64)
print("KONKLUSION")
print("=" * 64)
for k in (0, 1):
    a_i, b_i = 2 * k, 2 * k + 1
    print("\n%s:" % PAR[k])
    if haand[k] is None:
        print("  Ikke drejet i trin 3 - koer testen igen og drej begge hjul (et ad gangen).")
        continue
    kode, txt = vurder(haand[k], k)
    mkode, mtxt = vurder(t2["V" if k == 0 else "H"], k)
    egen_kob = (a_i, b_i) in fundet
    anden_kob = [p for p in fundet if (a_i in p or b_i in p) and p != (a_i, b_i)]
    if kode == "OK":
        if mkode in ("OK", "HURTIG", "STILLE"):
            print("  OK med haanden. Encoder, kabel og forbindelse til ESP32 virker.")
            if mkode == "STILLE":
                print("  Men motoren drejede ikke encoderen i trin 2 (motor/MX1508/fart for lav?).")
        else:
            print("  OK med haanden, men FEJL naar motoren koerer (%s)." % mkode)
            print("  => STOEJ FRA MOTOREN. Encoder og forbindelse er i orden. Tjek motorens stoejkondensatorer,")
            print("     C320-C323 og at encoderledninger ikke ligger taet op ad motorledningerne.")
    elif kode == "SAMMEN":
        if egen_kob:
            print("  A og B skifter samtidig, OG benene er forbundet uden encoder (trin 4).")
            print("  => FEJLEN ER PAA PRINTET (%s og %s er kortsluttet)." % (NAVN[a_i], NAVN[b_i]))
        else:
            print("  A og B skifter samtidig, men benene er IKKE forbundet paa printet (trin 4).")
            print("  => FEJLEN ER FOER PRINTET: encoderen, kablet eller stikket giver samme signal paa A og B.")
            print("     Tjek at stikket ikke sidder forskudt et ben, og at A- og B-ledningen gaar til hver sin pude.")
    elif kode in ("A_DOED", "B_DOED"):
        d_i = a_i if kode == "A_DOED" else b_i
        print("  %s skifter aldrig. I trin 1 var benet: %s." % (NAVN[d_i],
              "ukendt" if t1[d_i] is None else ("drevet" if t1[d_i] else "FLYDENDE")))
        print("  => Ledningen/lodningen fra encoderen til GPIO%d, broen paa printet eller encoderens %s-udgang." % (GPIO[d_i], NAVN[d_i][-1]))
        print("     Byt de to encoderstik og koer igen: foelger fejlen med stikket, er det encoderen/kablet.")
    elif kode == "STILLE":
        print("  Ingen skift med haanden. Enten drejede hjulet ikke, eller begge ben er doede.")
    else:
        print("  Signalet er forvraenget (%s): %s" % (kode, txt.split(" | ")[0]))
        print("  => Byt de to encoderstik og koer igen: foelger fejlen med stikket, er det encoderen/kablet,")
        print("     bliver den paa samme GPIO, er det printet.")
    for p in anden_kob:
        print("  OBS: %s er forbundet med %s paa printet (trin 4)." % (NAVN[p[0]], NAVN[p[1]]))
print("\nDHT11: %s" % ("OK" if dht_ok else "FEJL (tjek DATA til GPIO14 og 3,3 V til DHT11)"))
