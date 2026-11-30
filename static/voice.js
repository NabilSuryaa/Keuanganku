(function () {
  const start = document.getElementById('voice-start');
  const feedback = document.getElementById('voice-feedback');
  const status = document.getElementById('voice-status');
  const transcriptOutput = document.getElementById('voice-transcript');
  if (!start || !feedback || !status || !transcriptOutput) return;
  const rekeningInput = document.getElementById('rekening_id');
  if (rekeningInput) rekeningInput.addEventListener('change', () => rekeningInput.setCustomValidity(''));

  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition) {
    start.disabled = true;
    setState('unsupported', 'Pengenalan suara tidak tersedia di browser ini. Coba Chrome atau Edge, atau isi manual.');
    return;
  }

  const recognition = new Recognition();
  recognition.lang = 'id-ID';
  recognition.continuous = false;
  recognition.interimResults = true;

  let finalTranscript = '';
  let draftSubmitted = false;
  let recognitionError = false;

  start.addEventListener('click', () => {
    finalTranscript = '';
    draftSubmitted = false;
    recognitionError = false;
    transcriptOutput.hidden = true;
    transcriptOutput.textContent = '';
    setState('connecting', 'Mengaktifkan mikrofon…');
    start.disabled = true;
    try {
      recognition.start();
    } catch (error) {
      start.disabled = false;
      setState('error', 'Mikrofon belum siap. Coba tekan tombol sekali lagi.');
    }
  });

  recognition.onstart = () => {
    start.textContent = 'Mendengarkan…';
    setState('listening', 'Mikrofon aktif. Silakan mulai bicara.');
  };

  recognition.onspeechstart = () => {
    setState('speaking', 'Terdengar suara — silakan lanjutkan bicara.');
  };

  recognition.onspeechend = () => {
    setState('processing', 'Ucapan berhenti. Sedang menyelesaikan rekaman…');
  };

  recognition.onresult = event => {
    const finalParts = [];
    let interimTranscript = '';
    for (let i = 0; i < event.results.length; i += 1) {
      const words = event.results[i][0].transcript.trim();
      if (event.results[i].isFinal) {
        finalParts.push(words);
      } else {
        interimTranscript = (interimTranscript + ' ' + words).trim();
      }
    }
    finalTranscript = finalParts.join(' ').trim();

    const visibleTranscript = (finalTranscript + ' ' + interimTranscript).trim();
    if (visibleTranscript) {
      transcriptOutput.textContent = 'Terdengar: “' + visibleTranscript + '”';
      transcriptOutput.hidden = false;
    }

    if (finalTranscript && !draftSubmitted) {
      draftSubmitted = true;
      prepareDraft(finalTranscript);
    } else if (interimTranscript) {
      setState('speaking', 'Ucapan terdeteksi, sedang mendengarkan…');
    }
  };

  recognition.onerror = event => {
    recognitionError = true;
    const messages = {
      'not-allowed': 'Izin mikrofon ditolak. Izinkan mikrofon di pengaturan browser, lalu coba lagi.',
      'service-not-allowed': 'Layanan suara tidak diizinkan browser. Periksa izin mikrofon atau isi manual.',
      'no-speech': 'Belum terdengar ucapan. Tekan tombol lalu bicara setelah indikator aktif.',
      'audio-capture': 'Mikrofon tidak ditemukan. Periksa mikrofon perangkat dan izinnya.',
      'network': 'Pengenalan suara memerlukan koneksi internet. Coba lagi atau isi manual.'
    };
    setState('error', messages[event.error] || 'Suara tidak berhasil dikenali. Coba lagi atau isi manual.');
  };

  recognition.onend = () => {
    start.disabled = false;
    start.textContent = 'Mulai bicara';
    if (recognitionError || draftSubmitted) return;
    if (feedback.dataset.state === 'listening' || feedback.dataset.state === 'speaking' || feedback.dataset.state === 'processing') {
      setState('idle', 'Rekaman berakhir sebelum ucapan dikenali. Coba bicara lebih jelas dan dekat ke mikrofon.');
    }
  };

  async function prepareDraft(words) {
    setState('processing', 'Ucapan selesai. Sedang menyiapkan draf transaksi…');
    try {
      const response = await fetch('/api/voice-parse', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ teks: words, tanggal_lokal: localDate() })
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'Ucapan belum dapat dipahami.');

      const deskripsi = document.getElementById('deskripsi');
      const nominal = document.getElementById('nominal');
      const tanggal = document.getElementById('tanggal');
      const jenis = document.getElementById('jenis');
      const rekening = rekeningInput;
      deskripsi.value = result.deskripsi;
      deskripsi.dispatchEvent(new Event('input', { bubbles: true }));
      nominal.value = String(result.nominal);
      nominal.dispatchEvent(new Event('input', { bubbles: true }));
      tanggal.value = result.tanggal;
      jenis.value = result.jenis;
      let rekeningMessage = '';
      if (result.rekening_id && Array.from(rekening.options).some(option => option.value === String(result.rekening_id))) {
        rekening.value = String(result.rekening_id);
        rekening.setCustomValidity('');
        rekeningMessage = ' Rekening ' + result.rekening_nama + ' dipilih.';
      } else if (result.rekening_ambigu) {
        rekening.value = '';
        rekening.setCustomValidity('Pilih rekening yang dimaksud sebelum menyimpan.');
        rekeningMessage = ' Nama rekening cocok dengan beberapa pilihan (' + result.rekening_kandidat.join(', ') + '). Pilih rekening yang benar.';
      } else if (result.rekening_tidak_ditemukan) {
        rekening.value = '';
        rekening.setCustomValidity('Pilih rekening yang disebut atau tambahkan rekening itu terlebih dahulu.');
        rekeningMessage = ' Rekening yang disebut tidak ditemukan di daftar. Tambahkan di menu Rekening atau pilih rekening yang benar.';
      } else {
        rekening.setCustomValidity('');
      }
      setState('success', 'Selesai — draf terisi.' + rekeningMessage + ' Periksa deskripsi, kategori, nominal, dan tanggal sebelum menyimpan.');
    } catch (error) {
      setState('error', error.message || 'Gagal menyiapkan draf. Coba lagi atau isi manual.');
    }
  }

  function setState(state, message) {
    feedback.dataset.state = state;
    status.textContent = message;
  }

  function localDate() {
    const now = new Date();
    return [now.getFullYear(), String(now.getMonth() + 1).padStart(2, '0'), String(now.getDate()).padStart(2, '0')].join('-');
  }
})();
