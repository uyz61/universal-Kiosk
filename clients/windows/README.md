# Windows Duvar Tableti Kurulumu (Faz 1)

## En Kolay Kurulum (Çift Tıkla Ayar App)
1. `clients/windows/` klasörünü Windows tabletinize kopyalayın.
2. **`UniversalKiosk_Baslat.bat`** dosyasına çift tıklayın (Python yoksa otomatik kurulum başlatır).
3. İlk açılışta tarayıcı çubuğu olmayan sade **Windows Tablet Ayar App** penceresi açılır:
   - Home Assistant URL, Token, parlaklık, ses ve ekran koruyucu süresini girin.
   - **"Tablet açılışında / restartta Kiosk otomatik başlasın"** kutucuğunu işaretli bırakın.
   - **"Kaydet ve Kiosk'u Başlat"** butonuna dokunun.
4. Artık tablet **kapanıp açıldığında veya yeniden başlatıldığında** Windows açılışında otomatik olarak tam ekran Edge Kiosk başlatılır.
5. Daha sonra ayar değiştirmek istediğinizde **`UniversalKiosk_Ayarlar.bat`** dosyasına veya karttaki **Tablet Ayarları** butonuna tıklamanız yeterlidir.

*(İsteğe bağlı olarak Yönetici PowerShell ile `install_windows_kiosk.ps1` betiğini çalıştırarak C:\UniversalKiosk altına kurulum ve güvenlik duvarı port izni de ekleyebilirsiniz.)*
