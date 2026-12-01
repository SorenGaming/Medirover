"""Totaltest af roveren paa ca. 1 minut: forsyning, sensorer, NeoPixel, servo,
stoej paa encoderne og powerbanken under belastning.

Koer med F5 i Thonny med hjulene loeftet og powerbanken taendt.
"""
from machine import Pin, PWM, time_pulse_us
import machine
import time
from array import array

HVILE_S = 25
TEST_FART = 50
NEO_LYS = 25
NEO_LAST = 80
FARTFALD_ADVARSEL = 15
FARTFALD_FEJL = 30
START_VENT_S = 3

V_IN1, V_IN2, H_IN1, H_IN2 = 26, 27, 16, 17
ENC_V_A, ENC_V_B, ENC_H_A, ENC_H_B = 35, 32, 33, 25
IR_GPIO = ((36, "V"), (39, "M"), (34, "H"))
US_V = (21, 22)
US_H = (4, 19)
DHT_GPIO, LAAG_GPIO, SERVO_GPIO, NEO_GPIO, NEO_ANTAL = 14, 13, 23, 18, 24

LOG = "totaltest_log.txt"
res = []


def note(navn, status, info="", hjaelp=""):
    res.append((navn, status, info, hjaelp))
    print("  %-22s %-9s %s" % (navn, status, info))


def log(fase):
    try:
        with open(LOG, "a") as f:
            f.write(fase + "\n")
    except OSError:
        pass


def overskrift(t):
    print("\n--- %s ---" % t)
    log(t)


for g in (V_IN1, V_IN2, H_IN1, H_IN2):
    Pin(g, Pin.OUT, value=0)
PW = {}


def ny_pwm(g, freq):
    try:
        p = PWM(Pin(g), freq=freq, duty_u16=0)
    except TypeError:
        p = PWM(Pin(g), freq=freq)
    p.duty_u16(0)
    return p


def motor(navn, fart):
    """navn 'V' eller 'H', fart -100..100 (fortegn = IN1 eller IN2 som PWM)."""
    a, b = (V_IN1, V_IN2) if navn == "V" else (H_IN1, H_IN2)
    for g in (a, b):
        if g not in PW:
            PW[g] = ny_pwm(g, 1000)
    d = min(100, abs(int(fart))) * 65535 // 100
    if fart >= 0:
        PW[b].duty_u16(0)
        PW[a].duty_u16(d)
    else:
        PW[a].duty_u16(0)
        PW[b].duty_u16(d)


def motorer_stop():
    for p in PW.values():
        try:
            p.duty_u16(0)
        except Exception:
            pass


def motorer_frigiv():
    for g, p in PW.items():
        try:
            p.duty_u16(0)
            p.deinit()
        except Exception:
            pass
        Pin(g, Pin.OUT, value=0)
    PW.clear()


TAB = (0, 1, -1, 9, -1, 0, 9, 1, 1, 9, 0, -1, 9, -1, 1, 0)


class Enc:
    def __init__(self, ga, gb):
        self.a = Pin(ga, Pin.IN, None)
        self.b = Pin(gb, Pin.IN, None)
        self.c = array("i", [0, 0, 0, 0, 0])
        self.s = (self.a.value() << 1) | self.b.value()
        self.start()

    def start(self):
        self.s = (self.a.value() << 1) | self.b.value()
        self.hard = True
        try:
            self.a.irq(trigger=Pin.IRQ_RISING | Pin.IRQ_FALLING, handler=self._ka, hard=True)
            self.b.irq(trigger=Pin.IRQ_RISING | Pin.IRQ_FALLING, handler=self._kb, hard=True)
        except (TypeError, ValueError):
            self.hard = False
            self.a.irq(trigger=Pin.IRQ_RISING | Pin.IRQ_FALLING, handler=self._ka)
            self.b.irq(trigger=Pin.IRQ_RISING | Pin.IRQ_FALLING, handler=self._kb)

    def _ka(self, p):
        c = self.c
        c[1] += 1
        s = (self.a.value() << 1) | self.b.value()
        d = TAB[self.s * 4 + s]
        if d == 9:
            c[3] += 1
        elif d == 0:
            c[4] += 1
        else:
            c[0] += d
        self.s = s

    def _kb(self, p):
        c = self.c
        c[2] += 1
        s = (self.a.value() << 1) | self.b.value()
        d = TAB[self.s * 4 + s]
        if d == 9:
            c[3] += 1
        elif d == 0:
            c[4] += 1
        else:
            c[0] += d
        self.s = s

    def nulstil(self):
        for i in range(5):
            self.c[i] = 0
        self.s = (self.a.value() << 1) | self.b.value()

    def tal(self):
        return tuple(self.c)

    def stop(self):
        self.a.irq(handler=None)
        self.b.irq(handler=None)


def ping(trig, echo):
    """Afstand i cm, -1 = ekko men ude af raekkevidde, -2 = intet ekko (sensoren er doed/uden 5 V)."""
    t, e = Pin(trig, Pin.OUT, value=0), Pin(echo, Pin.IN, None)
    time.sleep_us(5)
    t.value(1)
    time.sleep_us(10)
    t.value(0)
    d = time_pulse_us(e, 1, 30000)
    if d == -2:
        return -2
    if d < 0:
        return -1
    return d / 58.0


def aux_lever():
    """5V_AUX forsyner HC-SR04. Uden 5 V kommer der aldrig en ekko-puls (-2)."""
    for tr, ec in (US_V, US_H):
        for _ in range(2):
            if ping(tr, ec) != -2:
                return True
            time.sleep_ms(30)
    return False


def signal_tjek():
    """Bliver signalbenene drevet? Encoderens 10k til 5 V og R314-R317 (15k til GND) holder hvert
    encoderben fast, og DHT11-modulets pull-up holder GPIO14 hoej. Et ben, der foelger ESP32's interne
    pull-up OG pull-down, flyder: stik ude, bro eller 15k mangler, eller DHT11 uden 3,3 V.
    GPIO35 har ingen intern pull og tjekkes ikke."""
    flyd = []
    for g, navn in ((ENC_V_B, "V-encoder B"), (ENC_H_A, "H-encoder A"), (ENC_H_B, "H-encoder B"), (DHT_GPIO, "DHT11")):
        p = Pin(g, Pin.IN, Pin.PULL_UP)
        time.sleep_us(300)
        u = p.value()
        p.init(Pin.IN, Pin.PULL_DOWN)
        time.sleep_us(300)
        d = p.value()
        p.init(Pin.IN, None)
        if u == 1 and d == 0:
            flyd.append(navn)
    return flyd


def signal_note(navn, encs=()):
    for e in encs:
        e.stop()
    flyd = signal_tjek()
    for e in encs:
        e.start()
    if flyd:
        note(navn, "FEJL", "flyder: " + ", ".join(flyd),
             "Ingen driver disse ben. Tjek at encoderstikkene sidder i, broerne og R314-R317 (15k til GND) paa "
             "encoderbenene, og at DHT11 har 3,3 V. Flyder alle encoderben, mangler encoder-5 V (JP302) eller GND.")
    else:
        note(navn, "OK", "encoder- og DHT-benene er drevet")
    return flyd


def neo(farve):
    try:
        import neopixel
        p = Pin(NEO_GPIO, Pin.OUT, value=0)
        time.sleep_ms(2)
        n = neopixel.NeoPixel(p, NEO_ANTAL)
        for i in range(NEO_ANTAL):
            n[i] = farve(i) if callable(farve) else farve
        n.write()
    except Exception as e:
        print("  (NeoPixel:", repr(e), ")")


SERVO = []


def servo(us):
    if not SERVO:
        SERVO.append(ny_pwm(SERVO_GPIO, 50))
    SERVO[0].duty_u16(us * 65535 // 20000)


def servo_slip():
    if SERVO:
        SERVO[0].duty_u16(0)
        SERVO[0].deinit()
        SERVO.clear()
    Pin(SERVO_GPIO, Pin.OUT, value=0)


def forrige_koersel():
    """Sidste fase i loggen, hvis forrige koersel ikke naaede til SLUT (laeses foer der skrives)."""
    try:
        with open(LOG) as f:
            linjer = [l.strip() for l in f if l.strip()]
        if linjer and linjer[-1] != "SLUT":
            return linjer[-1]
    except OSError:
        pass
    return None


def f_start(sidste):
    try:
        with open(LOG, "w") as f:
            f.write("START\n")
    except OSError:
        pass
    overskrift("1 Start og forsyning")
    navne = {getattr(machine, k, -99): k for k in ("PWRON_RESET", "HARD_RESET", "WDT_RESET",
                                                     "DEEPSLEEP_RESET", "SOFT_RESET")}
    rc = machine.reset_cause()
    if sidste:
        note("Sidste koersel", "FEJL", "stoppede i fasen '%s'" % sidste,
             "ESP32 genstartede eller mistede stroem midt i sidste test (eller du stoppede den selv). "
             "Skete det i belastnings- eller hvilefasen, er det powerbanken.")
    else:
        note("Sidste koersel", "OK", "ingen afbrudt koersel")
    if rc == getattr(machine, "WDT_RESET", -99):
        note("Genstartaarsag", "ADVARSEL", "WDT_RESET", "ESP32 haengte sidst og blev genstartet af vagthunden.")
    else:
        print("  (genstartaarsag: %s)" % navne.get(rc, rc))
    if aux_lever():
        note("5V_AUX ved start", "OK", "ultralydssensorerne svarer")
        return True
    note("5V_AUX ved start", "FEJL", "ingen af ultralydssensorerne svarer",
         "5V_AUX mangler: powerbanken (J102/Gen 1-grenen) er ikke sat i, ikke taendt eller allerede slukket. "
         "Resten af testen kan ikke bruges, foer det virker.")
    return False


def f_sensorer():
    overskrift("2 Sensorer")
    v = [Pin(g, Pin.IN, None).value() for g, _ in IR_GPIO]
    note("IR V/M/H", "OK", "%d %d %d  (1 = hvidt, 0 = sort/intet)" % tuple(v))
    for navn, (tr, ec) in (("Ultralyd V", US_V), ("Ultralyd H", US_H)):
        m = []
        for _ in range(3):
            m.append(ping(tr, ec))
            time.sleep_ms(60)
        gode = sorted(x for x in m if x > 0)
        if gode:
            note(navn, "OK", "%.0f cm" % gode[len(gode) // 2])
        elif -1 in m:
            note(navn, "ADVARSEL", "ekko, men intet inden for 5 m", "Hold en haand 20 cm foran og koer igen.")
        else:
            note(navn, "FEJL", "intet ekko", "Tjek trig/echo-ledning, deleren 10k/18k og 5 V til sensoren.")
    try:
        import dht
        s = dht.DHT11(Pin(DHT_GPIO))
        ok = False
        for _ in range(2):
            try:
                s.measure()
                ok = True
                break
            except OSError:
                time.sleep_ms(1100)
        if ok:
            note("DHT11", "OK", "%d C, %d %%" % (s.temperature(), s.humidity()))
        else:
            note("DHT11", "FEJL", "svarer ikke", "Tjek datakablet (GPIO14 direkte) og 3,3 V til DHT11.")
    except ImportError:
        note("DHT11", "FEJL", "dht-modulet mangler i MicroPython")
    note("Laagkontakt", "OK", "niveau %d" % Pin(LAAG_GPIO, Pin.IN, None).value(),
         "Tallet skal skifte, naar laaget lukkes/aabnes (test_rover.py test 6).")


def f_lys_og_servo():
    overskrift("3 NeoPixel og servo (se efter)")
    neo(lambda i: (NEO_LYS, NEO_LYS, NEO_LYS) if i < 12 else (NEO_LYS, 0, 0))
    for us in (1500, 1400, 1600, 1500):
        servo(us)
        time.sleep_ms(400)
    servo_slip()
    neo((0, 0, 0))
    note("NeoPixel", "SE SELV", "for skulle lyse hvid, bag roed i 1,6 s")
    note("Servo", "SE SELV", "skulle vippe lidt frem og tilbage")


def f_stoej_stille(ev, eh):
    overskrift("4a Encoderstoej, alt staar stille (4 s)")
    motorer_stop()
    time.sleep_ms(300)
    ev.nulstil()
    eh.nulstil()
    time.sleep_ms(4000)
    for navn, e in (("Encoder V stille", ev), ("Encoder H stille", eh)):
        k = e.c[1] + e.c[2]
        if k == 0:
            note(navn, "OK", "0 kanter")
        elif k <= 4:
            note(navn, "ADVARSEL", "%d kanter" % k, "Et par kanter kan komme af, at hjulet lige satte sig. Roer ikke hjulet.")
        else:
            note(navn, "FEJL", "%d kanter uden at hjulet drejer" % k,
                 "Stoej eller en loes forbindelse paa encoderledningen. Tjek C320-C323 ved motorstikkene, "
                 "stel (sort) og at ledningen ikke ligger op ad motorledningerne.")


def koer_maal(navn, fart, ms, encs):
    for e in encs:
        e.nulstil()
    motor(navn, fart)
    time.sleep_ms(ms)
    motorer_stop()
    time.sleep_ms(300)
    return [e.tal() for e in encs]


def f_stoej_koer(ev, eh):
    overskrift("4b Encoderstoej, en motor ad gangen (%d %%)" % TEST_FART)
    resultat = {}
    for navn, egen, anden, an in (("V", ev, eh, "H"), ("H", eh, ev, "V")):
        fr = koer_maal(navn, TEST_FART, 2000, (egen, anden))
        tb = koer_maal(navn, -TEST_FART, 2000, (egen, anden))
        print("  motor %s frem   : pos %6d  A %5d  B %5d  ugyldige %3d  uden skift %3d | %s-encoder %d kanter"
              % ((navn,) + fr[0][:5] + (an, fr[1][1] + fr[1][2])))
        print("  motor %s tilbage: pos %6d  A %5d  B %5d  ugyldige %3d  uden skift %3d | %s-encoder %d kanter"
              % ((navn,) + tb[0][:5] + (an, tb[1][1] + tb[1][2])))
        resultat[navn] = (fr[0], tb[0])
        if navn == "V":
            FORVENT.append((fr[0][1] + fr[0][2]) // 4)
        fejl, adv = [], []
        for ret, t in (("frem", fr[0]), ("tilbage", tb[0])):
            pos, ka, kb, ug, us = t
            if ka < 50 and kb < 50:
                fejl.append("%s: (naesten) ingen pulser - drejede hjulet?" % ret)
                continue
            if ka < 50:
                fejl.append("%s: A-ledningen (gul) giver ingen kanter" % ret)
            if kb < 50:
                fejl.append("%s: B-ledningen (groen) giver ingen kanter" % ret)
            if ka >= 50 and kb >= 50 and abs(ka - kb) > max(ka, kb) * 0.10:
                fejl.append("%s: A %d og B %d er for forskellige (ekstra/tabte kanter)" % (ret, ka, kb))
            tot = ka + kb
            if ug + us > tot * 0.02:
                fejl.append("%s: %d stoejkanter af %d (over 2 %%)" % (ret, ug + us, tot))
            elif ug + us > tot * 0.005:
                adv.append("%s: %d stoejkanter af %d" % (ret, ug + us, tot))
        if fr[0][1] >= 50 and tb[0][1] >= 50 and (fr[0][0] > 0) == (tb[0][0] > 0):
            fejl.append("positionen skifter ikke fortegn mellem frem og tilbage")
        kryds = fr[1][1] + fr[1][2] + tb[1][1] + tb[1][2]
        if kryds > 10:
            fejl.append("%s-encoderen gav %d kanter, mens kun motor %s koerte (krydstale/stoej)" % (an, kryds, navn))
        elif kryds > 2:
            adv.append("%s-encoderen gav %d kanter, mens kun motor %s koerte" % (an, kryds, navn))
        hj = ("Stoej fra motoren paa Hall-signalet. Tjek: C320-C323 ved motorstikkene, at motorens egne "
              "stoejkondensatorer sidder paa, at encoderledningerne ikke er bundtet med motorledningerne, "
              "og at stel (sort) er godt loddet. Maal ogsaa, at signalet skifter mellem ca. 0,1 og 3,0 V.")
        if fejl:
            note("Encoder %s koerer" % navn, "FEJL", "; ".join(fejl), hj)
        elif adv:
            note("Encoder %s koerer" % navn, "ADVARSEL", "; ".join(adv), hj)
        else:
            note("Encoder %s koerer" % navn, "OK", "ren kvadratur, ingen krydstale")
    return resultat


EFTER_LAST = []
FORVENT = []


def drejer(v):
    """Drejer hjulet rigtigt i sidste vindue? (mindst halvdelen af encodertestens fart)"""
    ref = FORVENT[0] if FORVENT and FORVENT[0] > 50 else 150
    return v[-1] >= ref // 2


def vinduer(e, fart_=60, n=3, ms=500):
    """Koer venstre motor n x ms fra stilstand; kanter (A+B) i hvert vindue. Viser opstartsforloebet."""
    ud = []
    e.nulstil()
    motor("V", fart_)
    for _ in range(n):
        f = e.c[1] + e.c[2]
        time.sleep_ms(ms)
        ud.append(e.c[1] + e.c[2] - f)
    motorer_stop()
    time.sleep_ms(300)
    return ud


def fart(t, ms):
    """A-kanter pr. sekund ud fra encodertallene t."""
    return t[1] * 1000 // ms


def f_belastning(ev, eh):
    overskrift("5 Powerbank under belastning (100 %)")
    settle, ms = 400, 1500
    motor("V", 100)
    time.sleep_ms(settle)
    ev.nulstil()
    time.sleep_ms(ms)
    v_alene = fart(ev.tal(), ms)
    motor("H", 100)
    time.sleep_ms(settle)
    ev.nulstil()
    eh.nulstil()
    time.sleep_ms(ms)
    v_begge, h_begge = fart(ev.tal(), ms), fart(eh.tal(), ms)
    neo((NEO_LAST, NEO_LAST, NEO_LAST))
    servo(1600)
    time.sleep_ms(200)
    ev.nulstil()
    eh.nulstil()
    t0 = time.ticks_ms()
    for us in (1400, 1600, 1400, 1600, 1500):
        servo(us)
        time.sleep_ms(300)
    ms_sn = max(1, time.ticks_diff(time.ticks_ms(), t0))
    v_sn, h_sn = fart(ev.tal(), ms_sn), fart(eh.tal(), ms_sn)
    ev.nulstil()
    eh.nulstil()
    t0 = time.ticks_ms()
    wifi = None
    try:
        import network
        w = network.WLAN(network.STA_IF)
        w.active(True)
        wifi = w.scan()
        w.active(False)
    except Exception as e:
        print("  (Wi-Fi:", repr(e), ")")
    ms_w = max(1, time.ticks_diff(time.ticks_ms(), t0))
    v_w, h_w = fart(ev.tal(), ms_w), fart(eh.tal(), ms_w)
    print("  med servo+NeoPixel: V %d, H %d | under Wi-Fi-skanning: V %d, H %d (%d ms)"
          % (v_sn, h_sn, v_w, h_w, ms_w))
    if h_begge and h_w * 100 < h_sn * 50 and v_w * 100 < v_sn * 50:
        print("  (begge hjul 'falder' kun under Wi-Fi: det er nok tabte pulser mens Wi-Fi skanner,"
              " ikke spaendingsfald)")
        v_fuld, h_fuld = v_sn, h_sn
    else:
        v_fuld, h_fuld = min(v_sn, v_w), min(h_sn, h_w)
    motorer_stop()
    servo_slip()
    neo((0, 0, 0))
    time.sleep_ms(300)
    lever = aux_lever()
    time.sleep_ms(1000)
    v = vinduer(ev)
    EFTER_LAST.append(v)
    if drejer(v):
        note("5V_MOTOR efter last", "OK", "venstre hjul drejer stadig %s" % (v,))
    elif lever:
        flyd = signal_note("Signalben efter last", (ev, eh))
        note("5V_MOTOR efter last", "FEJL", "venstre encoder viser %s lige efter lasten" % (v,),
             ("Encoderne er faldet ud (se Signalben efter last), saa det er ikke sikkert, at motoren stod stille."
              if flyd else
              "Enten slog motorgrenen (J101) fra under belastningen, eller venstre encoder faldt ud. "
              "Kig paa venstre hjul ved naeste koersel: drejer det her, er det encoderen."))
    print("  hjulfart (A-kanter/s):  V alene %d | begge: V %d, H %d | fuld last: V %d, H %d"
          % (v_alene, v_begge, h_begge, v_fuld, h_fuld))
    if wifi is not None:
        note("Wi-Fi under last", "OK" if wifi else "ADVARSEL",
             "%d net" % len(wifi) + (", staerkeste %d dBm" % max(x[3] for x in wifi) if wifi else ""),
             "" if wifi else "Ingen net fundet. Tjek antennen.")
    if v_alene < 100:
        if drejer(v):
            note("Powerbank last", "UKENDT", "venstre encoder gav ingen pulser under lasten, men virkede lige efter",
                 "Encoderen faldt ud under maalingen, saa lasten kan ikke vurderes. Tjek encoderstik og R314-R317 foerst.")
        else:
            note("Powerbank last", "FEJL", "venstre hjul drejer ikke ved 100 %",
                 "Motorgrenen (5V_MOTOR) har ingen stroem, motor V/MX1508 virker ikke, eller encoderen er ude.")
        return
    fald = [100 - 100 * v_begge // v_alene, 100 - 100 * v_fuld // v_alene]
    if h_begge:
        fald.append(100 - 100 * h_fuld // h_begge)
    st = max(fald)
    info = "fartfald %d %% ved begge motorer, %d %% ved fuld last" % (fald[0], max(fald[1:]))
    hj = ("Hjulfarten foelger spaendingen. Falder den meget, naar mere bliver taendt, kan powerbanken "
          "ikke levere stroemmen (eller ledningen/USB-C-stikket er for tyndt). Brug en powerbank med "
          "mindst 3 A pr. udgang eller PD, og korte, tykke kabler.")
    if not lever:
        note("Powerbank last", "FEJL", info + ", og 5V_AUX forsvandt bagefter",
             "Powerbanken slog fra under belastningen (overstroem-beskyttelse). " + hj)
    elif st >= FARTFALD_FEJL:
        note("Powerbank last", "FEJL", info, hj)
    elif st >= FARTFALD_ADVARSEL:
        note("Powerbank last", "ADVARSEL", info, hj)
    else:
        note("Powerbank last", "OK", info + ", 5V_AUX lever stadig")


def f_hvile():
    overskrift("6 Powerbank ved lav belastning (%d s, alt slukket)" % HVILE_S)
    motorer_frigiv()
    servo_slip()
    neo((0, 0, 0))
    t0 = time.ticks_ms()
    doed = None
    naeste = 5
    while time.ticks_diff(time.ticks_ms(), t0) < HVILE_S * 1000:
        s = time.ticks_diff(time.ticks_ms(), t0) // 1000
        if s >= naeste:
            print("  %2d s ... 5V_AUX %s" % (s, "lever" if doed is None else "VAEK"))
            naeste += 5
        if doed is None and not aux_lever():
            doed = time.ticks_diff(time.ticks_ms(), t0) / 1000
            print("  5V_AUX forsvandt efter %.1f s" % doed)
        time.sleep_ms(500)
    if doed is None:
        note("Powerbank hvile", "OK", "5V_AUX holdt i %d s med lav stroem" % HVILE_S,
             "Nogle powerbanks slukker foerst efter 30-60 s. Slukker bilen stadig, saa lad den staa "
             "taendt uden at koere i et par minutter og se efter.")
    else:
        note("Powerbank hvile", "FEJL", "5V_AUX forsvandt efter %.1f s uden belastning" % doed,
             "Powerbanken slukker automatisk, naar stroemmen er lav (auto-sluk). Det er sandsynligvis det, "
             "der skete med de gamle. Brug en powerbank med 'low current'/'always on'-tilstand "
             "(ofte dobbelt- eller langt tryk paa knappen), eller en der ikke har auto-sluk.")


def f_slut(ev, eh):
    overskrift("7 Slut: lever begge grene stadig?")
    lever = aux_lever()
    note("5V_AUX til sidst", "OK" if lever else "FEJL",
         "ultralyd svarer" if lever else "ultralyd svarer ikke",
         "" if lever else "5V_AUX er vaek: powerbanken (Gen 1-grenen) er slukket.")
    v = vinduer(ev)
    tot = sum(v)
    ref = EFTER_LAST[0] if EFTER_LAST else 0
    print("  kanter pr. 0,5 s ved 60 %%: %s (lige efter lasten: %s)" % (v, EFTER_LAST))
    ref_ok = ref and drejer(ref)
    if drejer(v) and ref_ok and v[0] < ref[0] * 0.5:
        note("5V_MOTOR til sidst", "FEJL", "hjulet startede langsomt: %s mod %s efter lasten" % (v, ref),
             "Motorgrenen sov og vaagnede foerst, da motoren traak stroem. Powerbanken gik i auto-sluk i "
             "hvilefasen (for lav stroem) og taendte igen ved belastning. Det giver hak/stop i koerslen. "
             "Brug powerbankens 'low current'-tilstand eller en lille fast belastning paa 5V_MOTOR.")
    elif drejer(v) and ref_ok and tot < sum(ref) * 0.7:
        note("5V_MOTOR til sidst", "FEJL", "hjulet drejer langsommere end lige efter lasten: %s mod %s" % (v, ref),
             "Motorgrenen leverer mindre end foer hvilefasen. Powerbanken er maaske gaaet i lavstroemstilstand.")
    elif drejer(v):
        note("5V_MOTOR til sidst", "OK", "venstre hjul drejer %s (efter lasten %s)" % (v, ref))
    elif lever and signal_note("Signalben til sidst", (ev, eh)):
        note("5V_MOTOR til sidst", "UKENDT", "venstre encoder viser %s, men signalbenene flyder" % (v,),
             "Encoderne kan ikke laeses, saa motorgrenen kan ikke vurderes. Ret signalbenene foerst.")
    elif lever:
        note("5V_MOTOR til sidst", "FEJL", "hjulet drejer ikke, men 5V_AUX lever",
             "Motorgrenen (J101/Gen 3) har mistet stroemmen. Viste '5V_MOTOR efter last' OK, slukkede "
             "den i hvilefasen (auto-sluk ved lav stroem). Ellers slog den fra under lasten.")
    else:
        note("5V_MOTOR til sidst", "UKENDT", "kan ikke maales, encoderne faar ogsaa 5V_AUX")
    motorer_frigiv()


def rapport(t_start):
    sek = time.ticks_diff(time.ticks_ms(), t_start) // 1000
    print("\n" + "=" * 60)
    print("TOTALTEST ROVER - RESULTAT (%d s)" % sek)
    print("=" * 60)
    for navn, st, info, _ in res:
        print("%-22s %-9s %s" % (navn, st, info))
    fejl = [r for r in res if r[1] == "FEJL"]
    adv = [r for r in res if r[1] in ("ADVARSEL", "UKENDT")]
    if fejl or adv:
        print("\nHVAD BETYDER DET:")
        for navn, st, info, hj in fejl + adv:
            if hj:
                print("- %s (%s): %s" % (navn, st, hj))
    print()
    if fejl:
        print("FEJL i: " + ", ".join(r[0] for r in fejl))
    elif adv:
        print("Ingen fejl, men se advarslerne.")
    else:
        print("ALT OK")
    print("(NeoPixel og servo skal du selv have set virke.)")


def main():
    t_start = time.ticks_ms()
    sidste = forrige_koersel()
    print("\n=== TOTALTEST ROVER (ca. 1 min) ===")
    print("Hjulene skal kunne dreje frit. Roer ikke bilen. Start om %d s ..." % START_VENT_S)
    time.sleep(START_VENT_S)
    ev = eh = None
    try:
        aux = f_start(sidste)
        signal_note("Signalben ved start")
        ev, eh = Enc(ENC_V_A, ENC_V_B), Enc(ENC_H_A, ENC_H_B)
        if not ev.hard:
            print("  (encoderne bruger bloede interrupts, saa ugyldige spring kan ogsaa vaere tabte kanter)")
        f_sensorer()
        f_lys_og_servo()
        if aux:
            f_stoej_stille(ev, eh)
            f_stoej_koer(ev, eh)
            f_belastning(ev, eh)
            f_hvile()
            f_slut(ev, eh)
        else:
            print("\n5V_AUX mangler, saa encoder- og powerbanktestene springes over.")
        log("SLUT")
    except KeyboardInterrupt:
        print("\nAfbrudt med Ctrl+C.")
        log("SLUT")
    finally:
        motorer_frigiv()
        servo_slip()
        neo((0, 0, 0))
        for e in (ev, eh):
            if e:
                e.stop()
    rapport(t_start)


main()
