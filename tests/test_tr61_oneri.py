"""TR61 v3: öneri cümlelerinin bilgisi, denetimi ve çıktıya eklenmesi (#111)."""
import copy
import io
import json
import re
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from src import ajan2_oneri as oneri
from src.ajan2_tr61 import PolicyValidationError
from src.ajan2_tr61_v3 import MODEL, analyze_v3, read_policies

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "data/ajan1/tr61/tr61-deprem-arsivi-task-result.json"
PORTFOLIO = ROOT / "data/policeler-tr61.csv"
SKILL = ROOT / "skills/ajan2-teminat-onerisi/SKILL.md"
KONUT, DASK, IS_YERI = "POL-00042", "POL-00059", "POL-00203"  # Gazipaşa, Gölhisar, Akseki


class OneriTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hazards = json.loads(ARCHIVE.read_text(encoding="utf-8"))["payload"]["output"]["ilce_tehlike_ozeti"]
        cls.policies = read_policies(PORTFOLIO)
        cls.packet = cls.make_packet(cls.policies)
        cls.items, cls.checks, cls.today = oneri.build_facts(cls.packet, cls.hazards, cls.policies)
        cls.facts = {name: facts for name, facts, _ in cls.items}
        cls.own = {k: v for _, _, own in cls.items for k, v in own.items()}
        cls.good = [line[2:] for line in SKILL.read_text(encoding="utf-8").splitlines() if line.startswith("> ")]

    @classmethod
    def make_packet(cls, policies, **options):
        rows, reference, decisions, summary = analyze_v3(cls.hazards, policies, **options)
        return {"envelope": {"created_at": "2026-12-24T09:00:00Z"},
                "payload": {"tool_trace": [], "output": {
                    "model": MODEL, "bolge_riskleri": rows, "katsayi_referansi": reference,
                    "teminat_kararlari": decisions, "teminat_ozeti": summary, "oneri_durumu": {"durum": "bekliyor"}}}}

    def problems(self, key, text):
        return "; ".join(oneri.check_sentence(text, self.checks[key]))

    def test_facts_match_issue_examples(self):
        self.assertEqual((len(self.items), len(self.own), len(self.checks)), (43, 147, 190))
        self.assertEqual(sum(f["policeler"]["suresi_dolmus"] for f in self.facts.values()), 162)
        gazipasa = self.facts["ANTALYA/GAZIPASA"]
        self.assertEqual([gazipasa[k] for k in ("katsayi", "risk", "ortalama_risk", "en_yakin_fay")],
                         ["0,73", "36,2", "49,6", "32 km"])
        home = self.own[KONUT]
        self.assertEqual([home[k] for k in ("karar", "bina_yasi", "deprem_teminati", "bitis_tarihi", "suresi_dolmus")],
                         ["artır", "4", "yok", "18 Kasım 2025", True])
        self.assertNotIn("TL", json.dumps([self.facts, self.own], ensure_ascii=False))

    def test_fixed_templates_are_gone(self):
        for row in self.packet["payload"]["output"]["bolge_riskleri"]:
            self.assertIsNone(row["police_onerisi"])
            self.assertEqual(len(row["risk_nedenleri"]), 3)
            for branch in row["branslar"].values():
                self.assertEqual(set(branch), {"police_sayisi"})

    def test_reasons_explain_distance_from_mean(self):
        rows = self.packet["payload"]["output"]["bolge_riskleri"]
        reasons = {r["ilce_anahtari"]: {n["bilesen"]: n["fark"] for n in r["risk_nedenleri"]} for r in rows}
        self.assertLess(reasons["GAZIPASA"]["fault"], 0)
        self.assertGreater(reasons["GOLHISAR"]["pga"], 0)
        subset = [p for p in self.policies if p["il_anahtari"] == "ANTALYA" and p["ilce"] == "Gazipaşa"]
        alone = self.make_packet(subset, allow_subset=True)["payload"]["output"]["bolge_riskleri"]
        self.assertEqual(alone, [r for r in rows if r["ilce_anahtari"] == "GAZIPASA"])

    def test_skill_examples_pass_their_own_rules(self):
        self.assertEqual(len(self.good), 4)
        for key, text in zip((DASK, KONUT, IS_YERI, "BURDUR/MERKEZ"), self.good):
            self.assertEqual(self.problems(key, text), "", key)

    def test_every_changed_number_is_rejected(self):
        for key, text in zip((DASK, KONUT, IS_YERI, "BURDUR/MERKEZ"), self.good):
            for m in re.finditer(r"\d+", text):
                changed = text[:m.start()] + str(int(m.group()) + 1) + text[m.end():]
                with self.subTest(metin=changed):
                    self.assertRegex(self.problems(key, changed), "uyuşmuyor|veride yok|yanlış")

    def test_swapped_units_are_rejected(self):
        dask = self.good[0]
        self.assertIn("uyuşmuyor", self.problems(DASK, dask.replace("6,2 km", "23 km")))
        self.assertIn("uyuşmuyor", self.problems(DASK, dask.replace("23 yaşındaki", "6 yaşındaki")))
        self.assertIn("uyuşmuyor", self.problems("ANTALYA/GAZIPASA", "Gazipaşa'da son 10 yılda 54 deprem olmuş."))
        self.assertNotIn("uyuşmuyor", self.problems("ANTALYA/GAZIPASA", "Gazipaşa'da son 10 yılda 31 deprem olmuş."))
        self.assertIn("virgül", self.problems(DASK, dask.replace("6,2", "6.2")))

    def test_counts_must_match_what_they_count(self):
        key = "ANTALYA/KONYAALTI"  # 6 poliçe: 5 süresi dolmuş, 3 artır, 3 koru, 2 deprem teminatsız
        text = ("Konyaaltı'nda katsayı 1,05. 6 poliçenin 5'inin süresi dolmuş; önce bunlar yenilenmeli, "
                "3 poliçenin teminatı artırılmalı, 3 poliçenin teminatı korunmalı.")
        self.assertEqual(self.problems(key, text), "")
        for old, new in (("6 poliçenin", "5 poliçenin"), ("5'inin", "4'ünün"), ("3 poliçenin teminatı artır", "2 poliçenin teminatı artır"),
                         ("3 poliçenin teminatı korun", "4 poliçenin teminatı korun")):
            with self.subTest(degisen=new):
                self.assertIn("uyuşmuyor", self.problems(key, text.replace(old, new)))
        self.assertIn("uyuşmuyor", self.problems(key, text.replace("3 poliçenin teminatı artır", "0 poliçeninki artır")))
        twice = self.good[3].replace("artırılmalı", "artırılmalı, diğer 2 poliçeninki korunmalı")
        self.assertEqual(self.problems("BURDUR/MERKEZ", twice), "")
        self.assertIn("iki kez", self.problems("BURDUR/MERKEZ", twice.replace("korunmalı", "artırılmalı")))
        self.assertIn("uyuşmuyor", self.problems(key, text.replace("3 poliçenin teminatı artır", "2 DASK poliçesinin bedeli artır")))
        text = "Konyaaltı'nda en yakın fay 5,0 km uzakta. Süresi dolmuş 5 poliçe yenilenmeli, sonra deprem teminatı olmayan 2 binaya teminat eklenmeli."
        self.assertEqual(self.problems(key, text), "")
        self.assertIn("uyuşmuyor", self.problems(key, text.replace("olmayan 2", "olmayan 4")))
        risk = "Kaş'ta son 10 yılda 522 deprem riski yükseltiyor. Süresi dolmuş 1 poliçe önce yenilenmeli."
        self.assertEqual(self.problems("ANTALYA/KAS", risk), "")
        self.assertIn("uyuşmuyor", self.problems(key, text.replace("dolmuş 5", "dolmuş 6")))

    def test_depth_is_not_fault_distance(self):
        # Aksu: en yakın fay 19 km, ortalama derinlik 47 km (#121 AFAD kataloğu sonrası).
        text = "Aksu'da en yakın fay 19 km uzakta, depremlerin ortalama derinliği 47 km."
        self.assertNotIn("uyuşmuyor", self.problems("ANTALYA/AKSU", text))
        self.assertIn("47 km", self.problems("ANTALYA/AKSU", text.replace("19 km", "47 km")))
        self.assertIn("19 km", self.problems("ANTALYA/AKSU", text.replace("47 km", "19 km")))

    def test_direction_in_other_wordings(self):
        # Gazipaşa ortalamanın %27 altında, POL-00042 medyanın %74 altında.
        for text in ("ortalamadan %27 düşük", "ortalamanın yalnızca %27 altında", "medyanından %74 daha düşük",
                     "medyana göre %74 düşük", "ortalamadan düşük", "medyana uzak (%74 altında)",
                     "medyanının %74 altındaki", "medyanının %74 altındayken", "medyana uzak, %74 altında",
                     "medyana uzak, yalnızca %74 altında"):
            for old, new in (("düşük", "yüksek"), ("altında", "üzerinde"), ("%27", "%74"), ("%74", "%27")):
                if old in text:
                    with self.subTest(metin=text.replace(old, new)):
                        self.assertNotIn("karşılaştırma", self.problems(KONUT, text))
                        self.assertIn("karşılaştırma yanlış", self.problems(KONUT, text.replace(old, new)))

    def test_rules(self):
        dask, home, shop, _ = self.good
        cases = [
            (KONUT, home.replace("%27 altında", "%27 üstünde"), "karşılaştırma yanlış"),
            (KONUT, home.replace("deprem teminatı eklenmeli", "teminat azaltılmalı"), "karar yönü yanlış"),
            (KONUT, home.replace("teminatı yok", "teminatı var"), ""),
            (IS_YERI, shop.replace("azaltılabilir", "artırılmalı"), "karar yönü yanlış"),
            (DASK, dask.replace("korunmalı", "azaltılmalı"), "karar yönü yanlış"),
            (DASK, dask.replace("korunmalı", "korunmalı ya da poliçe iptal edilmeli"), "iptal"),
            (DASK, dask.replace("bedel güncel beyanla korunmalı", "bedel güncel beyanla hazırlanmalı"), "karar açıkça"),
            (DASK, "Bina 23 yaşında ve en yakın fay 6 km uzakta, bedel korunmalı.", "süresinin dolduğu"),
            (DASK, dask.replace("önce yenilenmeli, bedel güncel beyanla korunmalı", "bedel korunmalı, sonra yenilenmeli"),
             "önce yenileme"),
            (DASK, dask.replace("korunmalı.", "korunmalı. Hasar kesinlikle karşılanır."), "garantisi"),
            (DASK, dask.replace("korunmalı.", "korunmalı, primi düşük kalır."), "fiyat"),
            (DASK, dask.replace("korunmalı.", "korunmalı (POL-00059)."), "poliçe numarası"),
            (DASK, "Poliçenin süresi 22 Mart 2025'te dolmuş. Önce yenilenmeli. Bedel korunmalı. Bina 23 yaşında.", "en fazla"),
            (DASK, "Poliçenin süresi dolmuş, önce yenilenmeli ve bedel korunmalı.", "somut veri"),
            ("BURDUR/MERKEZ", self.good[3].replace("Burdur Merkez", "İlçe"), "ilçe adı"),
            ("BURDUR/MERKEZ", "Merkez'de katsayı 1,26, en büyük deprem 6,9 ve 5 poliçenin süresi dolmuş.", "ne yapılacağı"),
        ]
        for key, text, expected in cases:
            with self.subTest(metin=text):
                self.assertIn(expected, self.problems(key, text))
        self.assertIn("öneri yok", self.problems(DASK, " "))
        risk = dask.replace("en yakın fay 6,2 km uzakta", "en yakın fay 6,2 km uzakta, bu riski artırıyor")
        self.assertEqual(self.problems(DASK, risk), "")

    def test_wording_that_numbers_cannot_catch(self):
        dask, home, shop, city = self.good
        cases = [
            (DASK, dask.replace("23 yaşındaki bina için DASK poliçesinin", "23 yaşındaki DASK poliçesinin"), "yaş binaya aittir"),
            (DASK, dask.replace("23 yaşındaki bina için DASK poliçesinin", "23 yaşındaki bina DASK poliçesinin"), "yaş binaya aittir"),
            (IS_YERI, shop.replace("5 yaşındaki binada bulunan iş yerinin", "5 yaşındaki bu iş yeri poliçesinin"), "yaş binaya aittir"),
            (DASK, dask.replace("23 yaşındaki bina için DASK poliçesinin", "23 yaşındaki binanın DASK poliçesinin"), ""),
            (DASK, dask.replace("bedel güncel beyanla", "23 yaşındaki yapının teminatı güncel beyanla"), ""),
            (DASK, dask.replace("bedel güncel beyanla", "23 yaşındaki yapı teminatı güncel beyanla"), "yaş binaya aittir"),
            (DASK, dask.replace("23 yaşındaki bina için", "23 yaşındaki bina ve düşük teminat için"), ""),
            (KONUT, home.replace("bu konut poliçesinde", "4 yaşındaki konutun poliçesinde"), ""),
            (KONUT, home.replace("eklenmeli", "eklenmeli ve teminat artırmalı"), "edilgen yaz"),
            (DASK, dask.replace("DASK", "dask"), "DASK büyük harfle"),
            (IS_YERI, shop.replace("iş yerinin", "i\u0307ş yerinin"), "bozuk harf"),
            (DASK, dask.replace("Gölhisar'da", "Gölhisar'de"), "Gölhisar'de yerine Gölhisar'da"),
            ("BURDUR/MERKEZ", city.replace("Burdur Merkez'de", "Merkez ilçesinde"), "hangi il belli değil"),
        ]
        for key, text, expected in cases:
            with self.subTest(metin=text):
                self.assertNotIn(text, self.good)
                if expected:
                    self.assertIn(expected, self.problems(key, text))
                else:
                    self.assertEqual(self.problems(key, text), "")

    def test_locative_suffix_of_every_district(self):
        expected = {"Kaş": "ta", "Yalvaç": "ta", "Gelendost": "ta", "Senirkent": "te", "Serik": "te", "Merkez": "de",
                    "Gönen": "de", "Kemer": "de", "Elmalı": "da", "Gündoğmuş": "ta", "Şarkikaraağaç": "ta", "Bucak": "ta"}
        for name, right in expected.items():
            for suffix in ("da", "de", "ta", "te"):
                with self.subTest(ad=name, ek=suffix):
                    self.assertEqual(oneri.locative_error(f"{name}'{suffix} bir bina.", name) == "", suffix == right)
        self.assertEqual(oneri.locative_error("Kaş'taki ve Kaş'tan", "Kaş"), "")

    def test_negated_actions_are_rejected(self):
        dask, home, shop, city = self.good
        raise_it = home.replace("eklenmeli", "eklenmeli ve teminat artırılmalı")
        self.assertEqual(self.problems(KONUT, raise_it), "")
        for wrong in ("artırılmamalı", "artırılmasın", "artırmayın", "artırılamaz", "artırılmadan bırakılmalı",
                      "artırılması gerekmez", "artırmaya gerek yok", "artırılması önerilmez", "artırılması doğru değil"):
            with self.subTest(ifade=wrong):
                self.assertIn("olumsuz öneri", self.problems(KONUT, raise_it.replace("artırılmalı", wrong)))
        for key, text in ((KONUT, home.replace("eklenmeli", "eklenmemeli")),
                          (KONUT, home.replace("önce yenilenmeli", "önce yenilenmemeli")),
                          (DASK, dask.replace("korunmalı", "korunmamalı")),
                          (IS_YERI, shop.replace("azaltılabilir", "azaltılmamalı")),
                          ("BURDUR/MERKEZ", city.replace("artırılmalı", "artırılmamalı"))):
            with self.subTest(metin=text):
                self.assertIn("olumsuz öneri", self.problems(key, text))
        for right in ("artırılması gerekmektedir", "artırılması önerilmektedir", "artırılmasını öneriyoruz"):
            self.assertEqual(self.problems(KONUT, raise_it.replace("artırılmalı", right)), "")
        risk = dask.replace("bedel güncel", "risk nedeniyle bedel azaltılmalı, bedel güncel")
        self.assertIn("karar yönü yanlış", self.problems(DASK, risk))

    def test_active_policy_is_not_called_expired(self):
        key = next(k for k, v in self.own.items() if not v["suresi_dolmus"] and v["karar"] == "koru")
        age = self.own[key]["bina_yasi"]
        ok = f"{age} yaşındaki binanın poliçesi {self.own[key]['bitis_tarihi']} tarihine kadar geçerli, teminat korunmalı."
        self.assertEqual(self.problems(key, ok), "")
        self.assertIn("dolmamış", self.problems(key, ok.replace("poliçesi", "poliçesinin süresi dolmuş,")))

    def test_repeated_sentences_are_rejected(self):
        keys = ["ANTALYA/GAZIPASA", "ANTALYA/KAS", "BURDUR/GOLHISAR", "ISPARTA/EGIRDIR"]
        checks = {k: self.checks[k] for k in keys}
        same = {k: f"{self.facts[k]['ilce']} için poliçeler yenilenmeli." for k in keys}
        self.assertIn("aynı cümle", str(oneri.check_all(same, checks, set())[keys[1]]))
        pattern = {k: f"{self.facts[k]['ilce']} için katsayı {self.facts[k]['katsayi']}." for k in keys}
        problems = oneri.check_all(pattern, checks, set())
        self.assertIn("aynı kalıp 4 kez", str(problems[keys[3]]))
        self.assertNotIn("aynı kalıp", str(problems[keys[2]]))
        other = dict(same, **{keys[0]: "Gazipaşa ve Kaş için poliçeler yenilenmeli."})
        self.assertIn("başka ilçe adı geçiyor: Kaş", str(oneri.check_all(other, checks, {"Kaş", "Gazipaşa"})[keys[0]]))

    def test_changed_policy_file_and_bad_date(self):
        with self.assertRaises(PolicyValidationError):
            oneri.build_facts(self.packet, self.hazards, self.policies[1:])
        bad = [dict(self.policies[0], bitis_tarihi="29.03.2025"), *self.policies[1:]]
        with self.assertRaises(PolicyValidationError):
            oneri.build_facts(self.packet, self.hazards, bad)
        v2 = copy.deepcopy(self.packet)
        v2["payload"]["output"]["model"] = "tr61-v2-taslak"
        with self.assertRaises(PolicyValidationError):
            oneri.build_facts(v2, self.hazards, self.policies)

    def test_commands_end_to_end(self):
        selected = [p for p in self.policies if p["ilce"] == "Gazipaşa"]
        with TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            csv_path, a2, folder = tmp / "p.csv", tmp / "a2.json", tmp / "oneri"
            fields = list(selected[0])
            csv_path.write_text("\n".join([",".join(fields)] + [",".join(p.values()) for p in selected]), encoding="utf-8")
            oneri.write_json(a2, self.make_packet(selected, allow_subset=True))
            common = ["--input", str(a2), "--ajan1-input", str(ARCHIVE), "--policeler", str(csv_path), "--klasor", str(folder)]

            def run(command, *extra):
                with redirect_stdout(io.StringIO()) as out:
                    return oneri.main([command, *common, *extra]), out.getvalue()
            self.assertEqual(run("hazirla")[0], 0)
            before = a2.read_bytes()
            self.assertEqual(run("ekle")[0], 1)
            texts = {"ilceler": {"ANTALYA/GAZIPASA": "Gazipaşa'da en yakın fay 32 km uzakta ve katsayı 0,73. 5 poliçeden "
                                 "4'ünün süresi dolmuş, önce bunlar yenilenmeli."}, "policeler": {KONUT: self.good[1]}}
            wrong = copy.deepcopy(texts)
            wrong["policeler"][KONUT] = self.good[1].replace("32 km", "12 km")
            oneri.write_json(folder / "cumle_1.json", wrong)
            code, out = run("denetle", "--parca", "1")
            self.assertEqual(code, 1)
            self.assertIn("12 km", out)
            self.assertEqual(run("ekle")[0], 1)
            self.assertEqual(a2.read_bytes(), before)
            oneri.write_json(folder / "cumle_1.json", texts)
            self.assertEqual(run("ekle"), (0, "[+] 2 öneri uygun, çıktıya eklendi\n"))
            output = oneri.read_json(a2)["payload"]["output"]
        self.assertEqual(output["bolge_riskleri"][0]["police_onerisi"], texts["ilceler"]["ANTALYA/GAZIPASA"])
        home = next(d for d in output["teminat_kararlari"] if d["police_id"] == KONUT)
        self.assertEqual((home["oneri"], home["bitis_tarihi"], home["suresi_dolmus"]), (self.good[1], "2025-11-18", True))
        self.assertEqual(output["oneri_durumu"], {"durum": "tamam", "degerlendirme_tarihi": "2026-12-24", "cumle_sayisi": 2})

    def test_rounding_and_dates(self):
        self.assertEqual([oneri.rounded(48.45, 1), oneri.rounded(0.69, 2), oneri.distance(6.24)], ["48,5", "0,69", "6,2 km"])
        self.assertEqual(oneri.long_date(date(2025, 8, 3)), "3 Ağustos 2025")


if __name__ == "__main__":
    unittest.main()
