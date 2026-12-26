"""Ajan 2 risk sonuçlarını denetler ve onaylanan girdiden yönetici raporu üretir."""

import argparse
import csv
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import re

if __package__:
    from .acp_cekirdek import ISO_UTC_RE, UUID4_RE, validate_rejection_envelope
    from .ajan3_tr61 import MODEL, MODEL_V2, denetle_tr61
    from .ajan3_tr61_v3 import MODEL_V3, SUTUNLAR, denetle_tr61_v3, policeleri_oku, rapor_v3, yonetici_ozeti
else:
    from ajan3_tr61 import MODEL, MODEL_V2, denetle_tr61
    from ajan3_tr61_v3 import MODEL_V3, SUTUNLAR, denetle_tr61_v3, policeleri_oku, rapor_v3, yonetici_ozeti
    from acp_cekirdek import ISO_UTC_RE, UUID4_RE, validate_rejection_envelope


AZAMI_YAS = timedelta(days=14)
# Poliçe başına ve grup sonucunda 0.005, risk skorunda 0.05 yuvarlama.
PRIM_TOLERANSI = 0.005 + 0.005 + 0.05 * 0.0085
SEHIR = re.compile(r"[A-Z]+")


def metin(deger):
    return isinstance(deger, str) and bool(deger.strip())


def tamsayi(deger):
    return type(deger) is int


def sayi(deger):
    return type(deger) is int or (type(deger) is float and math.isfinite(deger))


def tarih(deger):
    if isinstance(deger, str) and ISO_UTC_RE.fullmatch(deger):
        try:
            return datetime.fromisoformat(deger[:-1] + "+00:00")
        except ValueError:
            pass
    return None


def karar(hatalar):
    zarf = {
        "durum": "red" if hatalar else "onay",
        "hedef_ajan": "ajan2" if hatalar else None,
        "gerekce": "; ".join(f"{alan}: {neden}" for alan, neden in hatalar.items())
        if hatalar else "Mesaj, kayıt sayısı, risk ve prim sınırları, kaynak ve güncellik denetimden geçti.",
        "sorunlu_alanlar": list(hatalar),
    }
    if validate_rejection_envelope(zarf):
        raise RuntimeError("Geçersiz karar zarfı üretildi.")
    return zarf


def kaynak_indeksi(mesaj, run_id):
    if not isinstance(mesaj, dict):
        return {}
    zarf = mesaj.get("envelope")
    if not isinstance(zarf, dict) or zarf.get("run_id") != run_id or zarf.get("source_agent") != "ajan1":
        return {}
    payload = mesaj.get("payload")
    if not isinstance(payload, dict):
        return {}
    cikti = payload.get("output")
    kayitlar = cikti.get("kayitlar") if isinstance(cikti, dict) else None
    if kayitlar is None:
        kayitlar = payload.get("data")
    if not isinstance(kayitlar, list):
        return {}
    indeks = {}
    for kayit in kayitlar:
        if isinstance(kayit, dict):
            kimlik = kayit.get("kayit_id") or kayit.get("deprem_id")
            il = kayit.get("il_anahtari")
            if metin(kimlik) and metin(il):
                indeks.setdefault(kimlik, set()).add(il)
    return indeks


def denetle(mesaj, simdi, ajan1_mesaji=None, policeler=None, referans_policeler=None):
    hatalar = {}

    def nesne(deger, yol):
        if isinstance(deger, dict):
            return deger
        hatalar[yol] = "JSON nesnesi olmalı"
        return {}

    def dogrula(veri, yol, kurallar):
        for alan, (kosul, neden) in kurallar.items():
            if not kosul(veri.get(alan)):
                hatalar[f"{yol}.{alan}"] = neden

    zaman = (tarih, "geçerli ISO 8601 UTC zamanı olmalı")
    yazi = (metin, "boş olmayan metin olmalı")
    uuid4 = (lambda deger: metin(deger) and UUID4_RE.fullmatch(deger), "UUID4 olmalı")

    if not isinstance(mesaj, dict):
        return karar({"$": "Girdi bir JSON nesnesi olmalı."})

    zarf = nesne(mesaj.get("envelope"), "envelope")
    govde = nesne(mesaj.get("payload"), "payload")
    cikti = nesne(govde.get("output"), "payload.output")
    dogrula(zarf, "envelope", {
        "msg_id": uuid4, "run_id": uuid4, "created_at": zaman,
        "source_agent": (lambda v: v == "ajan2", "ajan2 olmalı"),
        "target_agent": (lambda v: v == "ajan3", "ajan3 olmalı"),
        "msg_type": (lambda v: v == "task_result", "task_result olmalı"),
        "schema_version": (lambda v: v == "1.0", "1.0 olmalı"),
        "seq": (lambda v: tamsayi(v) and v >= 1, "pozitif tamsayı olmalı"),
    })
    dogrula(govde, "payload", {
        "task_id": yazi,
        "status": (lambda v: v in ("success", "partial"), "success veya partial olmalı"),
    })
    dogrula(cikti, "payload.output", {
        "records": (lambda v: tamsayi(v) and v >= 0, "negatif olmayan tamsayı olmalı"),
        "data_ref": yazi, "summary": yazi,
    })
    kaynak = nesne(govde.get("source_ref"), "payload.source_ref")
    dogrula(kaynak, "payload.source_ref", {"url": yazi, "fetched_at": zaman})

    iz = govde.get("tool_trace")
    if not isinstance(iz, list) or not iz:
        hatalar["payload.tool_trace"] = "en az bir araç kaydı olmalı"
    else:
        for sira, kayit in enumerate(iz):
            yol = f"payload.tool_trace[{sira}]"
            adim = nesne(kayit, yol)
            dogrula(adim, yol, {
                "tool": yazi, "command": yazi, "started_at": zaman, "finished_at": zaman,
                "exit_code": (tamsayi, "tamsayı olmalı"),
            })
            baslangic = tarih(adim.get("started_at"))
            bitis = tarih(adim.get("finished_at"))
            if baslangic and bitis and bitis < baslangic:
                hatalar[f"{yol}.finished_at"] = "başlangıçtan önce olamaz"

    riskler = cikti.get("bolge_riskleri")
    risk_yolu = "payload.output.bolge_riskleri"
    if not isinstance(riskler, list) or not riskler:
        hatalar[risk_yolu] = "en az bir bölge riski olmalı"
        return karar(hatalar)
    if cikti.get("records") != len(riskler):
        hatalar["payload.output.records"] = "bölge risklerinin sayısıyla eşleşmeli"

    ajan1_govde = ajan1_mesaji.get("payload") if isinstance(ajan1_mesaji, dict) else None
    ajan1_cikti = ajan1_govde.get("output") if isinstance(ajan1_govde, dict) else None
    bolge = ajan1_cikti.get("bolge") if isinstance(ajan1_cikti, dict) else None
    tr61 = isinstance(bolge, dict) and bolge.get("kod") == "TR61"
    if cikti.get("model") == MODEL_V3:
        hatalar.update(denetle_tr61_v3(cikti, ajan1_mesaji, zarf.get("run_id"), policeler, simdi, referans_policeler,
                                       zarf.get("created_at")))
        sonuc = karar(hatalar)
        if not hatalar:
            sonuc.update(yonetici_ozeti(cikti))
        return sonuc
    if tr61 or cikti.get("model") in (MODEL, MODEL_V2) or cikti.get("kapsam") in ("tam-tr61", "csv-ilceleri"):
        hatalar.update(denetle_tr61(cikti, ajan1_mesaji, zarf.get("run_id"), policeler, simdi))
        return karar(hatalar)

    kaynaklar = kaynak_indeksi(ajan1_mesaji, zarf.get("run_id")) if ajan1_mesaji is not None else None
    for sira, kayit in enumerate(riskler):
        yol = f"{risk_yolu}[{sira}]"
        if not isinstance(kayit, dict):
            hatalar[yol] = "JSON nesnesi olmalı"
            continue
        dogrula(kayit, yol, {
            "il_anahtari": (lambda v: metin(v) and SEHIR.fullmatch(v), "ASCII büyük harflerle yazılmalı"),
            "ilce": yazi, "police_turu": yazi,
            "kaynak": (lambda v: metin(v) and all(metin(k) for k in v.split(",")),
                       "virgülle ayrılmış, boş olmayan kaynak kimlikleri içermeli"),
            "risk_skoru": (lambda v: sayi(v) and 0 <= v <= 100, "0–100 arasında sonlu sayı olmalı"),
            "prim_katsayisi": (lambda v: sayi(v) and v > 0, "pozitif ve sonlu sayı olmalı"),
            "uretim_zamani": zaman,
        })
        kaynak_yolu = f"{yol}.kaynak"
        if kaynaklar is not None and kaynak_yolu not in hatalar:
            il = kayit.get("il_anahtari")
            uyumsuz = [k.strip() for k in kayit["kaynak"].split(",")
                       if kaynaklar.get(k.strip()) != {str(il)}]
            if uyumsuz:
                hatalar[kaynak_yolu] = "aynı koşudaki Ajan 1 kaydı ve il ile eşleşmiyor: " + ", ".join(uyumsuz)
        risk_yolu_satir = f"{yol}.risk_skoru"
        prim_yolu = f"{yol}.prim_katsayisi"
        if kaynaklar is not None and risk_yolu_satir not in hatalar and prim_yolu not in hatalar:
            beklenen = 1 + kayit["risk_skoru"] * 0.0085
            tolerans = PRIM_TOLERANSI + 1e-12
            if not beklenen - tolerans <= kayit["prim_katsayisi"] <= beklenen + tolerans:
                hatalar[prim_yolu] = f"risk skoru ile uyumsuz (beklenen yaklaşık {beklenen:.4f})"
        uretim = tarih(kayit.get("uretim_zamani"))
        if uretim and uretim > simdi:
            hatalar[f"{yol}.uretim_zamani"] = "denetim zamanından sonra olamaz"
        elif uretim and simdi - uretim > AZAMI_YAS:
            hatalar[f"{yol}.uretim_zamani"] = "14 günden eski"
    return karar(hatalar)


def brans_tablosu(sirali):
    """Denetlenen V2 tutarlarını yeniden hesaplamadan rapora aktar."""
    kaynak = sirali[0]["nufus"]
    satirlar = [
        "", "## İlçe nüfusu ve branş bazında ortalama primler", "",
        f'[TÜİK ADNKS {kaynak["referans_yili"]}]({kaynak["kaynak_url"]}) · '
        f'Nüfus katkısı en fazla {kaynak["agirlik"]} puandır. Tutarlar TL cinsindendir.',
        "Karma ortalama tüm branşları kapsar. Poliçesi bulunmayan branşlarda tutar ve öneri yoktur.",
        "",
        "| İl / İlçe | Nüfus | Katkı (puan) | Branş | Adet | Mevcut ort. TL | Önerilen ort. TL | Teminat önerisi |",
        "| --- | ---: | ---: | --- | ---: | ---: | ---: | --- |",
    ]
    for kayit in sirali:
        nufus = kayit["nufus"]
        konum = f'{kayit["il_anahtari"]} / {kayit["ilce"]}'
        for ad in ("DASK", "Konut"):
            brans = kayit["branslar"][ad.lower()]
            adet = brans["police_sayisi"]
            mevcut = f'{brans["ortalama_mevcut_prim_tl"]:.2f}' if adet else "Veri yok"
            onerilen = f'{brans["ortalama_onerilen_prim_tl"]:.2f}' if adet else "Veri yok"
            oneri = brans["police_onerisi"] if adet else "Veri yok"
            satirlar.append(
                f'| {konum} | {nufus["deger"]} | {nufus["risk_katkisi"]:.3f} | {ad} |'
                f' {adet} | {mevcut} | {onerilen} | {oneri} |'
            )
    return satirlar


def kaynak_dagilimi_bolumu(ajan1_mesaji):
    """Ajan 1 `kaynak_ozeti` varsa rapora deprem arşivi kaynak dağılımı tablosunu ekler (#121)."""
    if not isinstance(ajan1_mesaji, dict):
        return []
    cikti = (ajan1_mesaji.get("payload") or {}).get("output") or {}
    ozet = cikti.get("kaynak_ozeti")
    if not isinstance(ozet, dict) or not ozet:
        return []
    k = ozet.get("kandilli") or {}
    a = ozet.get("afad") or {}

    def _tarih(item):
        r = item.get("tarih_araligi_utc") or {}
        lo, hi = r.get("en_eski"), r.get("en_yeni")
        return f"{str(lo)[:10]} – {str(hi)[:10]}" if lo and hi else "—"

    satirlar = [
        "", "## Deprem arşivi kaynak dağılımı", "",
        "| Kaynak | Kayıt sayısı | Tarih aralığı (UTC) | Açıklama |",
        "| --- | ---: | --- | --- |",
        f'| Kandilli (B.Ü. KRDAE-BDTİM) | {k.get("ham_tekil_kayit", k.get("arsivdeki_kayit", 0))} | {_tarih(k)} | Tarihsel arşiv (zeqdb) + canlı bülten |',
        f'| AFAD (Deprem Kataloğu + APIv2) | {a.get("ham_tekil_kayit", a.get("arsivdeki_kayit", 0))} | {_tarih(a)} | Karasal TR61 kayıtları (deniz hariç: {a.get("deniz_elendi", 0)} elendi) |',
        f'| İki kaynakta ortak (tek sayılan) | {ozet.get("iki_kaynakta_ortak", 0)} | — | Tekilleştirme kuralı: {ozet.get("eslestirme_kurali", "±15 sn ve ±0.25°")} |',
        f'| **Birleşik tekil toplam** | **{ozet.get("toplam_tekil_kayit", 0)}** | — | **Aynı deprem bir kez sayılmıştır** |',
    ]
    durum = str(a.get("katalog_durumu") or "")
    if durum in ("failed", "partial", "skipped_robots"):
        hata = str(a.get("katalog_hata") or "").strip()
        if durum == "partial":
            uyari = "> **Not:** AFAD Deprem Kataloğu kısmi çekilebildi; eksik yıllar Kandilli kayıtlarıyla sürdürüldü."
        else:
            uyari = "> **Not:** AFAD Deprem Kataloğundan veri alınamadı; program Kandilli verisiyle devam etti."
        if hata:
            uyari += f" Hata: `{hata}`"
        satirlar.extend(["", uyari])
    return satirlar


def raporla(mesaj, girdi, simdi, ajan1_mesaji=None):
    cikti = mesaj["payload"]["output"]
    if cikti.get("model") == MODEL_V3:
        return "\n".join([
            "# Emin Sigorta — Nihai Yönetici Raporu", "",
            f"Denetim zamanı (UTC) **{simdi.isoformat()}**",
            f"Girdi **{girdi}** · Ajan 2 mesajı `{mesaj['envelope']['msg_id']}`",
            f"Model **{cikti['model']}** · Kapsam **{cikti['kapsam']}**",
            "Eğitim amaçlı göreli risk endeksi. Fiyat teklifi veya ödeme garantisi değildir.",
            *rapor_v3(cikti),
            *kaynak_dagilimi_bolumu(ajan1_mesaji),
        ]) + "\n"
    riskler = cikti["bolge_riskleri"]
    sirali = sorted(riskler, key=lambda satir: satir["risk_skoru"], reverse=True)
    en_yuksek = sirali[0]
    ortalama = sum(satir["risk_skoru"] for satir in sirali) / len(sirali)
    satirlar = [
        "# Emin Sigorta — Nihai Yönetici Raporu", "",
        f"Denetim zamanı (UTC) **{simdi.isoformat()}**",
        f"Girdi **{girdi}** · Ajan 2 mesajı `{mesaj['envelope']['msg_id']}`",
        f"Ajan 2 işlem durumu **{mesaj['payload']['status']}**",
        "", "## Yönetici özeti", "",
        f"**{len(sirali)}** bölge kaydı denetimden geçti. Ortalama risk skoru **{ortalama:.2f}/100**.",
        f"En yüksek skor **{en_yuksek['risk_skoru']}/100** ile "
        f"**{en_yuksek['il_anahtari']} / {en_yuksek['ilce']}** bölgesinde. "
        f"Önerilen prim katsayısı **{en_yuksek['prim_katsayisi']}**.",
        "",
        "Bulgular prim değerlendirmesinde öncelik sıralaması için kullanılabilir. "
        "Girdi örnek veri ise sonuçlar da örnek değerlendirmedir.",
        "", "## Denetlenen kayıtlar", "",
        "| İl | İlçe | Poliçe | Risk | Prim katsayısı | Kaynak | Üretim zamanı (UTC) |",
        "| --- | --- | --- | ---: | ---: | --- | --- |",
    ]
    alanlar = ("il_anahtari", "ilce", "police_turu", "risk_skoru",
               "prim_katsayisi", "kaynak", "uretim_zamani")
    if mesaj["payload"]["output"].get("model") in (MODEL, MODEL_V2):
        satirlar[-2:] = [
            "| İl | İlçe | Poliçe sayısı | Risk | Prim katsayısı | Mevcut ortalama TL | Önerilen ortalama TL | Teminat önerisi |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
        ]
        alanlar = ("il_anahtari", "ilce", "police_sayisi", "risk_skoru", "prim_katsayisi",
                   "ortalama_mevcut_prim_tl", "ortalama_onerilen_prim_tl", "police_onerisi")
        satirlar[4:4] = [
            f"Model **{mesaj['payload']['output']['model']}** · Kapsam **{mesaj['payload']['output']['kapsam']}**",
            "Eğitim amaçlı göreli risk endeksi ve TL tahmini. Gerçek fiyat teklifi olarak kullanılmaz.",
        ]
    for kayit in sirali:
        hucreler = [str(kayit[alan]).replace("|", "\\|").replace("\n", " ").replace("\r", " ")
                    for alan in alanlar]
        satirlar.append("| " + " | ".join(hucreler) + " |")
    if mesaj["payload"]["output"].get("model") == MODEL_V2:
        satirlar.extend(brans_tablosu(sirali))
    satirlar.extend(kaynak_dagilimi_bolumu(ajan1_mesaji))
    return "\n".join(satirlar) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--ajan1-input", type=Path, help="Aynı ACP koşusundaki Ajan 1 JSON çıktısı")
    parser.add_argument("--policeler", type=Path, help="Aynı TR61 analizinde kullanılan poliçe CSV dosyası")
    parser.add_argument("--referans-policeler", type=Path,
                        help="TR61 v3: ilçe filtresi uygulanmış kullanıcı CSV'sinin süzülmemiş hali")
    parser.add_argument("--decision", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    yollar = [args.input, args.decision, args.report]
    if args.ajan1_input is not None:
        yollar.append(args.ajan1_input)
    if args.policeler is not None:
        yollar.append(args.policeler)
    if args.referans_policeler is not None:
        yollar.append(args.referans_policeler)
    if len({path.resolve() for path in yollar}) != len(yollar):
        parser.error("Girdi, karar ve rapor farklı dosyalar olmalı.")
    if args.decision.exists() or args.report.exists():
        parser.error("Karar ve rapor için bu çalıştırmaya ait yeni dosya yolları kullanın.")

    simdi = datetime.now(timezone.utc)
    try:
        mesaj = json.loads(args.input.read_text(encoding="utf-8"))
        ajan1_mesaji = None
        if args.ajan1_input is not None:
            ajan1_mesaji = json.loads(args.ajan1_input.read_text(encoding="utf-8"))
            if not isinstance(ajan1_mesaji, dict):
                raise ValueError("Ajan 1 çıktısı JSON nesnesi olmalı")
        policeler = None
        payload = mesaj.get("payload") if isinstance(mesaj, dict) else None
        output = payload.get("output") if isinstance(payload, dict) else None
        v3 = isinstance(output, dict) and output.get("model") == MODEL_V3
        if args.referans_policeler is not None and not v3:
            raise ValueError("--referans-policeler yalnızca TR61 v3 çıktısıyla kullanılır")
        gerekli = SUTUNLAR if v3 else {"police_id", "il", "ilce", "il_anahtari", "police_turu", "bina_yasi", "prim_tutari"}
        if args.policeler is not None:
            policeler = policeleri_oku(args.policeler, gerekli)
        referans = policeleri_oku(args.referans_policeler) if args.referans_policeler is not None else None
    except (OSError, ValueError, csv.Error) as exc:
        sonuc = karar({"$": f"Girdi okunamadı veya JSON çözümlenemedi ({exc})."})
    else:
        sonuc = denetle(mesaj, simdi, ajan1_mesaji, policeler, referans)

    if sonuc["durum"] == "onay":
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(raporla(mesaj, args.input, simdi, ajan1_mesaji=ajan1_mesaji), encoding="utf-8")
    cikti = json.dumps(sonuc, ensure_ascii=False, indent=2)
    args.decision.parent.mkdir(parents=True, exist_ok=True)
    args.decision.write_text(cikti + "\n", encoding="utf-8")
    print(cikti)
    return 0 if sonuc["durum"] == "onay" else 1


if __name__ == "__main__":
    raise SystemExit(main())