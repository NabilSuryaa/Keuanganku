// Prediksi kategori saat mengetik, ukur durasi input, dan format nominal.
(function(){
  const rpFmt=v=>{const d=String(v).replace(/\D/g,'');return d?'Rp '+d.replace(/\B(?=(\d{3})+(?!\d))/g,'.'):''};
  document.querySelectorAll('[data-rupiah]').forEach(el=>{el.addEventListener('input',()=>{el.value=rpFmt(el.value)});el.value=rpFmt(el.value)});
  const desk=document.getElementById('deskripsi'); if(!desk) return;
  const kat=document.getElementById('kategori'), box=document.getElementById('prediksi-box');
  const f={pred:document.getElementById('f-prediksi'),conf:document.getElementById('f-keyakinan'),dur:document.getElementById('f-durasi')};
  let t0=null, timer=null, dirty=false;
  kat.addEventListener('change',()=>{dirty=true});
  desk.addEventListener('input',()=>{ if(t0===null) t0=performance.now(); clearTimeout(timer); timer=setTimeout(run,250); });
  async function run(){
    const teks=desk.value.trim();
    if(!teks){box.hidden=true;f.pred.value=f.conf.value='';return}
    try{
      const r=await fetch('/api/prediksi',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({deskripsi:teks})});
      if(!r.ok) throw 0; render(await r.json());
    }catch(e){box.hidden=false;box.querySelector('[data-role=status]').textContent='Prediksi tidak tersedia. Pilih kategori secara manual.'}
  }
  function render(d){
    box.hidden=false; f.pred.value=d.kategori; f.conf.value=d.keyakinan;
    const pct=Math.round(d.keyakinan*100);
    box.querySelector('[data-role=chip]').textContent=d.kategori;
    box.querySelector('[data-role=pct]').textContent=pct+'%';
    box.querySelector('[data-role=bar]').style.width=pct+'%';
    box.querySelector('[data-role=alts]').textContent=d.top.slice(1).map(x=>x.kategori+' '+Math.round(x.keyakinan*100)+'%').join(', ');
    box.querySelector('[data-role=warn]').hidden=!d.rendah;
    box.querySelector('[data-role=status]').textContent=d.rendah?'':'Keyakinan cukup. Cek lalu simpan, atau ubah kategorinya.';
    if(d.rendah){ if(!dirty) kat.value=''; kat.required=true; } else if(!dirty){ kat.value=d.kategori; }
  }
  document.getElementById('form-tambah').addEventListener('submit',()=>{ if(t0!==null) f.dur.value=Math.round(performance.now()-t0); });
})();
