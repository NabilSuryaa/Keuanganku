// Kamera langsung di halaman (getUserMedia). Jika tidak tersedia, jatuh ke input file dengan capture (kamera bawaan HP).
(function () {
  const label = document.getElementById('btn-cam'), input = document.getElementById('cam');
  const panel = document.getElementById('kamera'), video = document.getElementById('video'), canvas = document.getElementById('kanvas');
  const info = document.getElementById('kamera-info'), status = document.getElementById('st');
  if (!label || !input) return;
  let stream = null;
  const pesan = t => { info.textContent = t; info.hidden = !t; };
  const stop = () => { if (stream) stream.getTracks().forEach(t => t.stop()); stream = null; video.srcObject = null; panel.hidden = true; };
  const bisa = () => !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);

  label.addEventListener('click', async e => {
    if (!bisa()) return; // tanpa kamera langsung (mis. http lewat Wi-Fi): biarkan input file/capture bekerja
    e.preventDefault(); pesan('');
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1080 } }, audio: false });
    } catch (err) {
      if (err && (err.name === 'NotAllowedError' || err.name === 'SecurityError')) pesan('Izin kamera ditolak. Izinkan kamera lewat ikon gembok di address bar, lalu coba lagi, atau pilih foto dari galeri.');
      else if (err && (err.name === 'NotFoundError' || err.name === 'OverconstrainedError')) pesan('Kamera tidak ditemukan di perangkat ini. Pilih foto dari galeri.');
      else pesan('Kamera tidak bisa dibuka. Tutup aplikasi lain yang memakai kamera, atau pilih foto dari galeri.');
      return;
    }
    video.srcObject = stream; panel.hidden = false;
    try { await video.play(); } catch (_) {}
    document.getElementById('btn-jepret').focus();
  });

  // Kirim foto: lewat input file (DataTransfer); jika browser tidak mendukung, kirim langsung dengan fetch.
  function kirim(file) {
    try { const dt = new DataTransfer(); dt.items.add(file); input.files = dt.files; input.form.submit(); return; } catch (_) {}
    const fd = new FormData(); fd.append(input.name || 'struk', file);
    fetch(input.form.action || location.href, { method: 'POST', body: fd }).then(r => r.text()).then(h => { document.open(); document.write(h); document.close(); })
      .catch(() => { status.hidden = true; pesan('Gagal mengirim foto. Coba lagi atau pilih dari galeri.'); });
  }
  document.getElementById('btn-tutup').addEventListener('click', stop);
  document.getElementById('btn-jepret').addEventListener('click', () => {
    const w = video.videoWidth, h = video.videoHeight;
    if (!w || !h) { pesan('Kamera belum siap. Tunggu sebentar lalu jepret lagi.'); return; }
    canvas.width = w; canvas.height = h; canvas.getContext('2d').drawImage(video, 0, 0, w, h);
    canvas.toBlob(blob => {
      if (!blob) { pesan('Gagal mengambil gambar. Coba lagi.'); return; }
      stop(); status.hidden = false; kirim(new File([blob], 'struk.jpg', { type: 'image/jpeg' }));
    }, 'image/jpeg', 0.9);
  });
  window.addEventListener('pagehide', stop);
})();
