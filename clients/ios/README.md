# iOS / iPadOS Duvar Tableti Kurulumu (Faz 2)

1. `universal_kiosk_ios.mobileconfig` profilini iPad'e AirDrop ile gönderin ve **Ayarlar -> Profil İndirildi** bölümünden yükleyin.
2. **Ayarlar -> Erişilebilirlik -> Denetimli Erişim (Guided Access)** özelliğini açın ve Otomatik Kilit: Asla olarak ayarlayın.
3. Apple Kısayollar (Shortcuts) uygulamasında **Güce Bağlandığında / Saatlik** otomasyon oluşturarak parlaklığı HA REST API'ye göre güncelleyebilirsiniz.
4. Duvar montajında pil şişmesini önlemek için `ha_ios_automations.yaml` ile akıllı priz döngüsünü (%20 - %80) mutlaka etkinleştirin.
