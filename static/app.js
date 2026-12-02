// Prediksi kategori saat mengetik, ukur durasi input, dan format nominal.
(function(){
  const rpFmt=v=>{const d=String(v).replace(/\D/g,'');return d?'Rp '+d.replace(/\B(?=(\d{3})+(?!\d))/g,'.'):''};
  document.querySelectorAll('[data-rupiah]').forEach(el=>{el.addEventListener('input',()=>{el.value=rpFmt(el.value)});el.value=rpFmt(el.value)});
  const scanRekening=document.getElementById('scan-rekening-semua');
  if(scanRekening) scanRekening.addEventListener('change',()=>{
    if(!scanRekening.value) return;
    document.querySelectorAll('[data-scan-rekening]').forEach(el=>{el.value=scanRekening.value});
  });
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

(function(){
  const bubbles=Array.from(document.querySelectorAll('.bg .b1, .bg .b2'));
  let drag=null;

  function bubbleAt(x,y){
    return bubbles.find(bubble=>{
      const rect=bubble.getBoundingClientRect();
      const dx=(x-(rect.left+rect.width/2))/(rect.width/2);
      const dy=(y-(rect.top+rect.height/2))/(rect.height/2);
      return dx*dx+dy*dy<=1;
    });
  }

  function isInteractive(target){
    return Boolean(target.closest('a,button,input,select,textarea,[role="button"]'));
  }

  function begin(bubble,x,y,pointerId){
    const rect=bubble.getBoundingClientRect();
    const baseX=parseFloat(bubble.style.getPropertyValue('--drag-x'))||0;
    const baseY=parseFloat(bubble.style.getPropertyValue('--drag-y'))||0;
    drag={bubble,x,y,pointerId,baseX,baseY,left:rect.left-baseX,top:rect.top-baseY,width:rect.width,height:rect.height,moved:false};
  }

  function move(x,y){
    if(!drag) return;
    const dx=x-drag.x,dy=y-drag.y;
    if(!drag.moved&&Math.hypot(dx,dy)<5) return;
    drag.moved=true;
    drag.bubble.classList.add('dragging');
    const nextX=Math.max(-drag.left,Math.min(window.innerWidth-drag.left-drag.width,drag.baseX+dx));
    const nextY=Math.max(-drag.top,Math.min(window.innerHeight-drag.top-drag.height,drag.baseY+dy));
    drag.bubble.style.setProperty('--drag-x',nextX+'px');
    drag.bubble.style.setProperty('--drag-y',nextY+'px');
  }

  function finish(){
    if(drag) drag.bubble.classList.remove('dragging');
    drag=null;
  }

  document.addEventListener('pointerdown',event=>{
    if(event.pointerType==='touch'||event.button!==0||isInteractive(event.target)) return;
    const bubble=bubbleAt(event.clientX,event.clientY);
    if(bubble) begin(bubble,event.clientX,event.clientY,event.pointerId);
  });
  document.addEventListener('pointermove',event=>{
    if(drag&&event.pointerId===drag.pointerId){
      move(event.clientX,event.clientY);
      if(drag.moved) event.preventDefault();
    }else if(event.pointerType==='mouse'){
      document.body.style.cursor=bubbleAt(event.clientX,event.clientY)&&!isInteractive(event.target)?'grab':'';
    }
  },{passive:false});
  document.addEventListener('pointerup',event=>{if(drag&&event.pointerId===drag.pointerId) finish();});
  document.addEventListener('pointercancel',event=>{if(event.pointerType!=='touch'&&drag&&event.pointerId===drag.pointerId) finish();});

  let touchId=null;
  document.addEventListener('touchstart',event=>{
    if(event.touches.length!==1||isInteractive(event.target)) return;
    const touch=event.touches[0],bubble=bubbleAt(touch.clientX,touch.clientY);
    if(!bubble) return;
    touchId=touch.identifier;
    begin(bubble,touch.clientX,touch.clientY,touchId);
  },{passive:true});
  document.addEventListener('touchmove',event=>{
    if(!drag||touchId===null) return;
    const touch=Array.from(event.touches).find(item=>item.identifier===touchId);
    if(!touch) return;
    const distance=Math.hypot(touch.clientX-drag.x,touch.clientY-drag.y);
    if(distance>=5&&event.cancelable) event.preventDefault();
    move(touch.clientX,touch.clientY);
  },{passive:false});
  const finishTouch=event=>{
    if(touchId===null) return;
    if(!Array.from(event.changedTouches).some(item=>item.identifier===touchId)) return;
    touchId=null;
    finish();
  };
  document.addEventListener('touchend',finishTouch);
  document.addEventListener('touchcancel',finishTouch);
})();

(function(){
  const amounts=Array.from(document.querySelectorAll('[data-count-up]'));
  if(!amounts.length||window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const formatter=new Intl.NumberFormat('id-ID',{maximumFractionDigits:0});
  const duration=1100;

  amounts.forEach(amount=>{
    const target=Number(amount.dataset.countUp);
    if(!Number.isFinite(target)||Math.abs(target)>Number.MAX_SAFE_INTEGER||target===0) return;
    let startTime;
    amount.textContent='Rp 0';
    const animate=now=>{
      if(startTime===undefined) startTime=now;
      const progress=Math.min((now-startTime)/duration,1);
      const eased=1-Math.pow(1-progress,3);
      const value=Math.round(target*eased);
      amount.textContent=(value<0?'− ':'')+'Rp '+formatter.format(Math.abs(value));
      if(progress<1) requestAnimationFrame(animate);
    };
    requestAnimationFrame(animate);
  });
})();

(function(){
  const banner=document.querySelector('[data-undo-expires]');
  if(!banner) return;
  const expiry=Date.parse(banner.dataset.undoExpires);
  const countdown=banner.querySelector('[data-undo-countdown]');
  function update(){
    const seconds=Math.max(0,Math.ceil((expiry-Date.now())/1000));
    countdown.textContent=seconds+' dtk';
    if(seconds===0){banner.remove();clearInterval(timer);}
  }
  const timer=setInterval(update,200);
  update();
})();
