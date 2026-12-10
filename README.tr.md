<div align="center">

# 🎨 Blender Theme Maker

**Blender temalarını Blender'ın içinde tasarla, canlı önizle, kaydet ve paylaş.**

[![Blender](https://img.shields.io/badge/Blender-4.5%20LTS%20%E2%86%92%205.3-E87D0D?logo=blender&logoColor=white)](#-uyumluluk)
[![Version](https://img.shields.io/badge/version-2.2.0-2EA44F)](https://github.com/180LVL/Blender-Theme-Maker/releases/latest)
[![License: GPL v3](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)
[![Python](https://img.shields.io/badge/python-bpy%20only-3776AB?logo=python&logoColor=white)](#-geliştiriciler-için)
[![No dependencies](https://img.shields.io/badge/dependencies-none-success)](#-geliştiriciler-için)
[![Languages](https://img.shields.io/badge/UI-English%20%7C%20T%C3%BCrk%C3%A7e-informational)](#-arayüz-dili)

**[English](README.md)** · **Türkçe** · **[⬇ İndir](https://github.com/180LVL/Blender-Theme-Maker/releases/latest)** · **[📖 Kullanım Kılavuzu (EN)](docs/USER_GUIDE.md)**

<img src="docs/images/screenshots/manager_library.png" alt="Tema Yapıcı penceresi (F7) - Kütüphane" width="780">

<sub>Tema Yapıcı penceresi: 3B görünümde <b>F7</b>'ye bas</sub>

</div>

Blender Theme Maker, Blender için eksiksiz bir tema stüdyosudur. Blender'ın **gerçek** temasını düzenler;
değiştirdiğin her renk arayüzde anında görünür. Palet oluştur, bir görselden tema üret, okunabilirlik için
kontrastı denetle, temalarını dosya ya da paket olarak paylaş.

---

### 📸 Ekran görüntüleri

<table>
<tr>
<td width="50%"><img src="docs/images/screenshots/design_palette.png" alt="Palet"><br><b>Palet</b> · 10 renkli palet, uyum kuralları, canlı eşleme</td>
<td width="50%"><img src="docs/images/screenshots/smart_image.png" alt="Görselden tema"><br><b>Görselden tema</b> · herhangi bir resimden tema oluştur</td>
</tr>
<tr>
<td><img src="docs/images/screenshots/smart_generator.png" alt="Üretici"><br><b>Üretici</b> · 16 stil, koyu / açık ton, tohum</td>
<td><img src="docs/images/screenshots/smart_access.png" alt="Kontrast"><br><b>Kontrast</b> · tek tıkla düzelten WCAG denetimi</td>
</tr>
<tr>
<td><img src="docs/images/screenshots/design_editor.png" alt="Renkler"><br><b>Renkler</b> · aranabilir tüm tema renkleri ve değerleri</td>
<td><img src="docs/images/screenshots/design_preview.png" alt="Önizleme Stüdyosu"><br><b>Önizleme Stüdyosu</b> · istenen temada örnek arayüz öğeleri</td>
</tr>
</table>

### ✨ Özellikler

| | |
|---|---|
| 🎨 **Tasarım Stüdyosu** | 10 renkli palet sistemi, renk uyumu kuralları, paletin temaya canlı eşlenmesi, HEX / RGB / RGBA düzenleme, Önizleme Stüdyosu, A/B tema karşılaştırma, geri al/yinele zaman çizelgesi ve anlık kayıtlar |
| 🧠 **Akıllı Tasarımcı** | **Görselden tema** (PNG, JPG, EXR, ...), **16 stilli** tema üretici (12 koyu, 4 açık) ve tekrarlanabilir tohum, tek tıkla Akıllı Düzeltme yapan **WCAG kontrast denetimi**, renk önerileri |
| 🗂 **Tema Yöneticisi** | Kategori, etiket, favori ve aramalı kütüphane, Hızlı Geçiş, `.zip` tema paketleri, geri yükleme noktaları ve otomatik yedekler |
| ☀️ **Açık temalar** *(2.2'de yeni)* | Professional Light, Minimal Light, Paper, Soft Pastel ve her stili koyu ya da açık yapan **Ton** seçeneği |
| 📄 **Blender XML temaları** *(2.2'de yeni)* | Blender'ın kendi `.xml` temalarını içe aktar, temanı *Tercihler > Temalar* için `.xml` olarak dışa aktar |
| 🌍 **Türkçe arayüz** *(2.2'de yeni)* | Blender'ın dili Türkçe olduğunda otomatik olarak Türkçe; aksi halde İngilizce |

**Güvenlik öncelikli:** içe aktarılan her dosya doğrulanır (boyut sınırları, yapı, değer türleri), paketler
tehlikeli dosya yollarına ve zip bombalarına karşı denetlenir, XML sıkı sınırlarla okunur ve **tema dosyasındaki
hiçbir şey çalıştırılmaz**. İnternet erişimi, veri toplama ya da üçüncü parti paket yoktur.

### ⬇ Kurulum

1. [Son sürümden](https://github.com/180LVL/Blender-Theme-Maker/releases/latest) **`blender_theme_maker-2.2.0.zip`** dosyasını indir.
2. Blender'da **Edit > Preferences > Get Extensions** bölümünü aç.
3. Sağ üstteki **⌄** menüsünden **Install from Disk...** seç ve ZIP'i göster (ya da ZIP'i Blender'a sürükle).
4. Bu kadar - eklenti otomatik olarak etkinleşir.

### 🚀 Hızlı başlangıç

- Fare 3B Görünüm Alanının üzerindeyken **F7**'ye basarak Tema Yapıcı penceresini aç
  ya da 3B görünümün kenar çubuğundaki (**N**) **Theme Maker** sekmesini kullan.
- Soldan bir sayfa seç: *Palet*, *Görsel*, *Üretici*, *Kütüphane*, ...
- Değişiklikler canlıdır ve geri alınabilir. Sonuç hoşuna gidince **Temayı Kaydet**'e, Blender'ın bir dahaki
  sefere bu temayla açılması için **Tercihleri Kaydet**'e tıkla.

### ✅ Uyumluluk

| Blender | Durum |
|---|---|
| 5.3 | ✅ Test edildi (5.3.1) |
| 5.2 LTS | ✅ Test edildi (5.2.5) |
| 5.1 | ✅ Test edildi (5.1.2) |
| 4.5 LTS | ✅ Test edildi (4.5.17) |
| 4.5'ten eski | ❌ Desteklenmiyor |

Her sürüm, Blender sürümü başına 300 otomatik test ve Blender'ın olay simülasyonuyla çalışan arayüz
testleriyle denetlenir. Tema özellikleri çalışma anında keşfedilir; her sürüm yalnızca kendinde olan renkleri gösterir.

### 🌍 Arayüz dili

Eklenti Blender'ın çeviri sistemini kullanır. Varsayılan olarak İngilizcedir; *Edit > Preferences > Interface >
Translation* Türkçe yapıldığında **Türkçe** görünür.

### 📖 Belgeler

Ayrıntılı **[Kullanım Kılavuzu](docs/USER_GUIDE.md)** (İngilizce) tüm sayfaları, tema dosya biçimini, paketleri,
geri yükleme ve yedekleri, kısayolu, dosya konumlarını ve sorun gidermeyi anlatır.
Sürüm geçmişi için **[CHANGELOG.md](CHANGELOG.md)** dosyasına bak.

### 🛠 Geliştiriciler için

`bpy` üzerinde saf Python; renk, paket ve XML modüllerinin Blender bağımlılığı yoktur. Testler her zaman geçici
bir Blender profilinde çalışır, kendi ayarlarına asla dokunmaz:

```bash
bash tests/run_tests.sh "/path/to/blender"
```

### 🤝 Katkı

Hata bildirimleri ve fikirler [Issues](https://github.com/180LVL/Blender-Theme-Maker/issues) bölümüne
yazılabilir. Pull request'ler de memnuniyetle karşılanır - lütfen önce testleri çalıştır.

### 📜 Lisans

Telif hakkı © 2026 180LVL. Blender gibi [GPL-3.0-or-later](LICENSE) lisansıyla dağıtılır. Blender Theme Maker bağımsız bir eklentidir; Blender Foundation
tarafından yapılmamış, onaylanmamış ya da desteklenmemektedir. "Blender", Blender Foundation'ın ticari markasıdır.

---

<div align="center">
<sub>Geliştiren: <a href="https://github.com/180LVL">180LVL</a></sub>
</div>
