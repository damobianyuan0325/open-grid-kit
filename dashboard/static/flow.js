(() => {
  "use strict";

  const node = document.querySelector(".ps-studio");
  const get = selector => node.querySelector(selector);
  const en = new URLSearchParams(location.search).get("lang") === "en";
  const say = (zh, eng) => en ? eng : zh;
  if (en) {
    document.documentElement.lang = "en";
    document.querySelectorAll("[data-en]").forEach(el => el.textContent = el.dataset.en);
    get(".ps-home").href = "/?lang=en";
    Object.assign(get(".ps-language"), { href: "/flow", textContent: "中文", lang: "zh-CN" });
  }
  node.querySelectorAll("[data-label]").forEach(el => {
    if (en) el.setAttribute("aria-label", el.dataset.label);
    el.title = el.getAttribute("aria-label");
  });

  const clock = new Intl.DateTimeFormat("en-GB", {
    timeZone: "UTC", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23"
  });
  const quantity = new Intl.NumberFormat("en-US", {
    useGrouping: false, maximumFractionDigits: 8
  }).format;
  const valid = x => typeof x === "string" && x.trim() !== "" && Number.isFinite(+x);
  const positive = x => valid(x) && +x > 0;
  const timestamp = x => Number.isSafeInteger(x) && x >= 0 && x <= 8.64e15;
  function signed(x, n = 5) {
    if (x == null) return "—";
    if (Math.abs(x) < 1e-12) x = 0;
    const value = Math.abs(x);
    const amount = value && value < 10 ** -n ? "<" + (10 ** -n).toFixed(n) : value.toFixed(n);
    return (x < 0 ? "−" : x > 0 ? "+" : "") + amount;
  }

  async function read(path) {
    const response = await fetch(path, {
      credentials: "omit", mode: "same-origin", redirect: "error",
      cache: "no-store", signal: AbortSignal.timeout(18000)
    });
    if (!response.ok) throw Error("Data unavailable");
    return response.json();
  }

  // Book snapshots never affect the playback clock or the synthetic P&L.
  const wings = [get(".ps-bid"), get(".ps-ask")];
  let depthBusy = false;
  function drawBook(book) {
    const source = book?.source === "demo" ? say("模拟盘口", "Demo book") : "Hyperliquid";
    get(".ps-market").textContent = book
      ? source + " · " + clock.format(book.time) + " UTC"
      : say("盘口暂不可用", "Book unavailable");
    const levels = book ? [book.bids.slice(0, 5), book.asks.slice(0, 5)] : [[], []];
    const max = Math.max(0, ...levels.flat().map(level => +level[1]));
    wings.forEach((wing, index) => {
      const lines = levels[index];
      wing.querySelector(".ps-best").textContent = lines.length ? quantity(lines[0][0]) : "—";
      const rows = lines.map(([price, size]) => {
        const line = document.createElement("div");
        line.className = "ps-level";
        line.style.setProperty("--bar", (100 * size / max).toFixed(2) + "%");
        for (const value of [price, size]) {
          const cell = document.createElement("span");
          cell.textContent = quantity(value);
          line.append(cell);
        }
        return line;
      });
      wing.querySelector(".ps-levels").replaceChildren(...rows);
    });
  }
  async function readDepth() {
    if (document.hidden || depthBusy) return;
    depthBusy = true;
    try {
      const data = await read("/api/market");
      const validSide = (levels, ask) => Array.isArray(levels) && levels.length &&
        levels.slice(0, 5).every((row, i) => Array.isArray(row) && positive(row[0]) &&
          positive(row[1]) && (!i || (ask ? +row[0] > +levels[i - 1][0] : +row[0] < +levels[i - 1][0])));
      if (!["demo", "hyperliquid"].includes(data.source) || !timestamp(data.time) ||
          !validSide(data.bids, false) || !validSide(data.asks, true) ||
          +data.bids[0][0] >= +data.asks[0][0]) throw Error("Invalid book");
      drawBook(data);
    } catch {
      drawBook(null);
    } finally {
      depthBusy = false;
    }
  }

  // Keep frames without fills so the final mark and unrealized P&L stay exact.
  // If a frame has multiple fills, report frame totals only after its last fill.
  function sequence(frames) {
    let gain = 0, loss = 0, count = 0, lastFill = null;
    const result = [];
    if (!Array.isArray(frames)) throw Error("Invalid replay");
    for (const frame of frames) {
      if (!timestamp(frame.at) || ![frame.realized, frame.unrealized, frame.net].every(valid) ||
          !Array.isArray(frame.fills)) throw Error("Invalid frame");
      const fills = frame.fills.length ? frame.fills : [null];
      fills.forEach((fill, i) => {
        if (frame.fills.length) {
          if (!["buy", "sell"].includes(fill.side) || !positive(fill.size) ||
              !positive(fill.price) || !valid(fill.pnl)) throw Error("Invalid fill");
          if (+fill.pnl > 0) gain += +fill.pnl;
          else loss += +fill.pnl;
          count++;
          lastFill = { ...fill, at: frame.at };
        }
        const complete = i === fills.length - 1;
        result.push({
          gain, loss, count, lastFill, value: fill ? +fill.pnl : null,
          realized: complete ? +frame.realized : null,
          unrealized: complete ? +frame.unrealized : null,
          net: complete ? +frame.net : null
        });
      });
    }
    return result;
  }

  const motion = matchMedia("(prefers-reduced-motion: reduce)");
  let instant = 0, raf = 0, previousFrame = 0, selected = 0, paused = true;
  let phase = 0, step = 0, rows = [];

  const canvas=get(".ps-canvas"),jets=get(".ps-jets"),ctx=canvas.getContext("2d"),j=jets.getContext("2d");
  let gapStart=0,gapEnd=0,splitY=0,w=0,h=0,x=0,y=0,r=0,small=false,targets=[],origin=[],active=1,previousFx=-1;
  const colors=["#59fddd","#88bbff","#ff9876"],tau=2*Math.PI;
  const seeds=Array.from({length:290},(_,i)=>[(.15+i*.618034)%1,(.21+i*.43617)%1,(.7+i*.7533)%1,(.52+i*.51923)%1]);
  const glows=colors.map(col=>{
    const c=document.createElement("canvas");c.width=c.height=64;const g=c.getContext("2d");
    const z=g.createRadialGradient(32,32,0,32,32,32);
    for(const [a,b] of [[0,"#ffffff"],[.04,col],[.17,col+"80"],[.5,col+"1e"],[1,col+"00"]])z.addColorStop(a,b);
    g.fillStyle=z;g.fillRect(0,0,64,64);return c;
  });
  const glow=(a,b,size,c)=>ctx.drawImage(glows[c],a-size,b-size,size*2,size*2);
  function resize(){
    const box=jets.getBoundingClientRect(),area=canvas.getBoundingClientRect();
    const dpr=Math.min(2,devicePixelRatio||1);
    w=area.width;h=area.height;small=w<=760;
    for(const [c,g,f] of [[jets,j,box],[canvas,ctx,area]]){
      c.width=Math.round(f.width*dpr);c.height=Math.round(f.height*dpr);g.setTransform(dpr,0,0,dpr,0,0);
    }
    const pos=e=>{const b=e.getBoundingClientRect();return [b.x-box.x+b.width/2,b.y-box.y+b.height/2];};
    targets=[pos(get(".ps-gain b")),pos(get(".ps-loss b"))];
    origin=pos(get(".ps-focus"));
    gapStart=get(".ps-summary").getBoundingClientRect().top-box.top;
    gapEnd=get(".ps-bid").getBoundingClientRect().bottom-box.top;
    splitY=get(".ps-foot").getBoundingClientRect().top-box.top;
    x=origin[0]+box.left-area.left;y=origin[1]+box.top-area.top;
    r=Math.min(w*(small?.368:.217),h*(small?.184:.34));
    node.style.setProperty("--core",r+"px");
    paint();
  }
  function polygon(points,fill,line,weight=1){
    ctx.beginPath();
    for(const [i,[a,b]] of points.entries())i?ctx.lineTo(a,b):ctx.moveTo(a,b);
    ctx.closePath();
    if(fill){ctx.fillStyle=fill;ctx.fill()}
    if(line){ctx.strokeStyle=line;ctx.lineWidth=weight;ctx.stroke()}
  }
  // Faceted glass with a rotating bevel and split cyan/copper highlights.
  function prism(t){
    const yaw=.26*Math.sin(t*.38),tilt=Math.sin(t*.68)*.04;
    ctx.rotate(tilt);
    const gem=(factor,offset,twist)=>Array.from({length:8},(_,i)=>{
      const a=tau*i/8+offset;
      const u=Math.cos(a),v=Math.sin(a),z=1+twist*Math.sin(a*2+t*.41);
      return [r*(u*1.13+v*yaw*.35)*factor*z,r*(v+u*yaw*.26)*factor*z];
    });
    const inner=gem(.695,.095,.025),rim=gem(.93,-.1+Math.cos(t*.26)*.16,.04),outer=gem(1.08,.04,.068);
    function facet(a,b,c,k,alpha){
      const mid=(a[0]+b[0]+c[0])/3;
      const col=mid<0?["#0fffcf","#309efa","#30dfdc"]:["#fa9274","#fc646e","#f3b07e"];
      const g=ctx.createLinearGradient(...a,...b);
      const idx=k%3;
      g.addColorStop(0,col[idx]+"0a");g.addColorStop(.72,col[(idx+1)%3]+"a3");g.addColorStop(1,col[idx]+"23");
      ctx.globalAlpha=alpha;polygon([a,b,c],g,col[idx]+"b0",.88);
    }
    for(let i=0;i<8;i++){
      const k=(i+1)%8,a=.55+.32*Math.sin(t*1.24+i*1.8);
      facet(inner[i],rim[i],inner[k],i,.72-a*.5);
      facet(inner[k],rim[k],rim[i],k,a);
      facet(rim[i],outer[i],rim[k],k,a*.6);
      facet(outer[i],outer[k],rim[k],i,.33);
      ctx.globalAlpha=.24;
      for(let line=1;line<=6;line++){
        const s=line/7;ctx.beginPath();ctx.moveTo(...rim[i]);ctx.lineTo(inner[k][0]*s+rim[k][0]*(1-s),inner[k][1]*s+rim[k][1]*(1-s));
        ctx.strokeStyle=i>=2&&i<=5?"#75ffe7":"#ffb983";ctx.lineWidth=.48;ctx.stroke();
      }
    }
    ctx.globalAlpha=1;
    const sheen=ctx.createLinearGradient(-r,0,r,0);
    ["#59fcde","#89caff","#a183f9","#ff8762"].forEach((c,i)=>sheen.addColorStop(i/3,c));
    polygon(inner,"#071426c9",sheen,1.2);polygon(outer,null,"#abc8ff67",.7);
    for(let i=0;i<8;i++){
      const k=(i+1)%8;const s=(t*.28+i*.531)%1;
      const [a,b]=[0,1].map(k2=>outer[i][k2]*(1-s)+outer[k][k2]*s);
      ctx.globalAlpha=.65+.25*Math.cos(t+i);glow(a,b,r*.102,a<0?0:2);
    }
  }
  // Independent isometric prisms, extruded along a vertical axis.
  function tiles(t){
    const a=r*.104,b=a*.52;
    for(let line=-10;line<=10;line++)for(let u=-6;u<=6;u++){
      const v=line-u;if(Math.abs(v)>6)continue;
      const X=(v-u)*a,Y=line*b+r*.09;
      const d=Math.hypot(v,u),q=(1+Math.cos(d*1.32-t*1.7+Math.sin(t*.8+u*.3)))*.5;
      const height=(.5+q*2.85+.36*Math.sin(u+t))*a;
      const col=X<-a?colors[0]:X>a?colors[2]:colors[1];
      const alpha=Math.max(.04,Math.min(1,(Math.hypot(X/r,Y/r*1.55)-.26)*1.45));
      ctx.globalAlpha=alpha*(.44+q*.55);
      const c=Y-height,dx=a*.95,dy=b*.95;
      polygon([[X-dx,c],[X,c+dy],[X,Y+dy],[X-dx,Y]],"#0a2333",col+"48",.6);
      polygon([[X+dx,c],[X,c+dy],[X,Y+dy],[X+dx,Y]],col+"25",col+"78",.54);
      polygon([[X-dx,c],[X,c-dy],[X+dx,c],[X,c+dy]],col+(q>.83?"9f":"4b"),col,.65);
      if(q>.96)glow(X,c,a*1.3,X<0?0:2);
    }
    ctx.globalAlpha=1;
  }
  function meteor(t){
    for(const [a,b,c,d] of seeds.slice(0,small?75:123)){
      const p=(a+t*(.075+.18*b))%1;
      const X=((c-.5)*3.1-.65*(p-.5))*r,Y=(p-.5)*2.54*r;
      const len=(.09+.39*d)*r;
      const color=X<0?0:2;
      const g=ctx.createLinearGradient(X+len*.26,Y-len,X,Y);
      g.addColorStop(0,colors[color]+"00");g.addColorStop(.9,colors[color]+"b7");g.addColorStop(1,"#fff");
      ctx.globalAlpha=Math.sin(p*Math.PI)*Math.max(.08,Math.min(.88,Math.abs(X/r)*1.35))*(.5+d*.5);
      ctx.beginPath();ctx.moveTo(X+len*.26,Y-len);ctx.lineTo(X,Y);
      ctx.strokeStyle=g;ctx.lineWidth=.46+1.5*d;ctx.stroke();
      if(b>.38)glow(X,Y,5+11*d,color);
    }
    ctx.globalAlpha=1;
  }
  function paint(){
    if(!w||!h||!ctx||!j)return;
    ctx.clearRect(0,0,w,h);
    ctx.save();ctx.translate(x,y);
    for(const [a,b,c,d] of seeds){
      const X=(a-.5)*3.3*r,Y=(b-.5)*2.5*r;
      const size=.42+c*1.3;
      ctx.fillStyle=X<0?"#89ffe8":"#ffc2ab";
      ctx.globalAlpha=(.3+.27*Math.cos(instant*1.5+d*37))*Math.sin(a*Math.PI)*Math.sin(b*Math.PI);
      ctx.fillRect(X,Y,size,size);
    }
    ctx.globalAlpha=1;ctx.save();
    const fx=selected||Math.floor(instant/12)%3+1;
    if(fx!==active||previousFx<0){
      active=fx;previousFx=instant;
      get(".ps-scenes").querySelectorAll("button").forEach((b,i)=>{
        b.setAttribute("aria-pressed",String(i===selected));b.classList.toggle("ps-hot",i===active);
      });
    }
    if(!small){ctx.beginPath();ctx.rect(-w*.27,-y,w*.54,h);ctx.clip();}
    else{ctx.beginPath();ctx.rect(-x,-y,w,y+r*1.21);ctx.clip();}
    [null,prism,tiles,meteor][fx](instant);
    ctx.restore();
    const soft=ctx.createRadialGradient(0,0,.07*r,0,0,r*(fx===1?.74:1));
    soft.addColorStop(0,"#050c1afa");soft.addColorStop(.52,"#060d1bf0");soft.addColorStop(1,"#050c1a00");
    ctx.fillStyle=soft;ctx.fillRect(-r,-r,2*r,2*r);ctx.restore();
    j.clearRect(0,0,jets.width,jets.height);
    if (!paused && !motion.matches && rows[step]?.value && phase > 0) {
      fly(rows[step], Math.min(1, phase));
    }
  }
  // Fly the signed receipt to its running subtotal; credit it exactly once, at arrival.
  function fly(row,p){
    const sign=row.value<0?1:-1,col=row.value===0?"#c8daec":sign===1?colors[2]:colors[0];
    const [a,b]=origin,[tx,ty]=targets[sign>0?1:0];
    const point=q=>{
      const ease=v=>v*v*(3-2*v);
      if(small){
        const Y=b+r*.48+(ty-b-r*.48)*q;
        const k=Math.max(0,Math.min(1,(Y-gapEnd)/Math.max(1,splitY-gapEnd+18)));
        return [a+(tx-a)*ease(k),Y];
      }
      return [a+sign*(r*.45+(Math.abs(tx-a)-r*.45)*ease(q)),b+r*.22+q*(ty-b-r*.22)-Math.sin(q*Math.PI)*r*.1];
    };
    const [u,v]=point(p);j.save();j.globalAlpha=Math.min(1,p*5,(1-p)*8);
    j.strokeStyle=col;j.lineCap="round";
    for(let k=0;k<13;k++){
      j.lineWidth=2.5-.18*k;j.beginPath();j.moveTo(...point(Math.max(0,p-k*.011)));j.lineTo(...point(Math.max(0,p-(k+1)*.011)));j.stroke();
    }
    // At small widths keep the signed tag out of the two ladders. A spark
    // crosses the narrow gutter, then the value resolves above its subtotal.
    if (small && v > gapStart - 16 && (v < gapEnd + 16 || v > splitY + 2)){j.fillStyle=col;j.beginPath();j.arc(u,v,2.4,0,tau);j.fill();j.restore();return;}
    j.font="bold "+(small?11:15)+"px ui-monospace,monospace";
    j.textAlign="center";j.textBaseline="middle";
    const label=signed(row.value),pad=j.measureText(label).width/2+8;
    const margin=pad+5;
    j.translate(Math.max(margin,Math.min(w-margin,u)),v);j.rotate(sign*.115*Math.sin(p*tau));
    j.fillStyle="#081323f5";j.lineWidth=1;j.beginPath();
    if (j.roundRect) j.roundRect(-pad,-12,pad*2,24,6);
    else j.rect(-pad,-12,pad*2,24);
    j.fill();j.stroke();j.fillStyle=col;j.fillText(label,0,1);j.restore();
  }

  const pause = get(".ps-pause");
  const finished = () => step === rows.length;
  function buttons() {
    node.dataset.paused = String(paused);
    const title = finished() ? say("再次播放", "Play again")
      : paused ? say("继续回放", "Resume") : say("暂停回放", "Pause");
    pause.title = title;
    pause.setAttribute("aria-label", title);
    pause.querySelector("path").setAttribute("d", paused ? "M7 4l12 8-12 8z" : "M8 5v14m8-14v14");
    get(".ps-end").disabled = finished();
    get(".ps-replay").disabled = pause.disabled = !rows.length;
  }
  function post(pulse = false) {
    const row = rows[step - 1] ?? { net: 0, realized: 0, unrealized: 0, gain: 0, loss: 0, count: 0 };
    const fill = row.lastFill;
    for (const key of ["net", "realized", "unrealized"]) {
      get(".ps-" + key).textContent = signed(row[key], 5);
    }
    get(".ps-gain b").textContent = signed(row.gain, 5);
    get(".ps-loss b").textContent = signed(row.loss, 5);
    const delta = get(".ps-delta");
    delta.textContent = fill
      ? say("上笔 ", "Last ") + signed(+fill.pnl, 5) + " USDC"
      : say("等待首笔成交", "Waiting for first fill");
    delta.dataset.tone = +fill?.pnl > 0 ? "gain" : +fill?.pnl < 0 ? "loss" : "flat";
    get(".ps-detail").textContent = fill
      ? (fill.side === "buy" ? say("买入 ", "Buy ") : say("卖出 ", "Sell ")) +
        quantity(fill.size) + " × " + quantity(fill.price) + " · " + clock.format(fill.at) + " UTC"
      : "";
    node.dataset.step = String(step);
    node.dataset.complete = String(finished());
    const fills = rows[rows.length - 1].count;
    get(".ps-progress").textContent = fills
      ? row.count + " / " + fills + say(" 笔", " fills")
      : say("无成交", "No fills");
    node.style.setProperty("--progress", String(step / rows.length));
    node.style.setProperty("--digits", String(Math.max(6, get(".ps-net").textContent.length)));
    buttons();
    if (pulse && row.value != null && !motion.matches) {
      const target = row.value === 0 ? delta : get(row.value > 0 ? ".ps-gain b" : ".ps-loss b");
      target.animate?.([{ transform: "scale(1.08)", filter: "brightness(1.7)" },
        { transform: "none", filter: "none" }], {duration: 380});
      get(".ps-net").animate?.([{ transform: "translateY(6px)", opacity: .45 },
        { transform: "none", opacity: 1 }], {duration: 260});
    }
  }

  // Consume each event once. Pause at the last frame, including any closing mark.
  function loop(ms) {
    raf = 0;
    if (document.hidden || paused) return;
    if (!previousFrame || ms - previousFrame >= (small ? 40 : 33)) {
      const elapsed = previousFrame ? Math.min(.09, (ms - previousFrame) / 1000) : 0;
      previousFrame = ms;
      if (!motion.matches) instant += elapsed;
      phase += elapsed / (rows[step].value == null ? .2 : .85);
      if (phase >= 1) {
        step++;
        phase = 0;
        paused = finished();
        post(true);
      }
      paint();
    }
    if (!paused) raf = requestAnimationFrame(loop);
  }
  function wake() {
    if (raf) cancelAnimationFrame(raf);
    raf = previousFrame = 0;
    if (!document.hidden && !paused) raf = requestAnimationFrame(loop);
    else paint();
  }
  function jump(end) {
    if (!rows.length) return;
    phase = 0;
    step = end ? rows.length : 0;
    paused = end;
    post();
    wake();
  }
  pause.onclick = () => {
    if (finished()) return jump(false);
    paused = !paused;
    buttons();
    wake();
  };
  get(".ps-end").onclick = () => jump(true);
  get(".ps-replay").onclick = () => jump(false);
  get(".ps-scenes").onclick = event => {
    const button = event.target.closest("[data-fx]");
    if (!button) return;
    selected = Number(button.dataset.fx);
    previousFx = -1;
    paint();
  };
  const full = get(".ps-full");
  full.hidden = !document.fullscreenEnabled;
  full.onclick = async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await node.requestFullscreen();
    } catch {
      full.hidden = true;
    }
  };
  motion.addEventListener("change", event => {
    if (event.matches) jump(true);
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) readDepth();
    wake();
  });

  async function start() {
    try {
      const data = await read("/api/demo");
      if (data.source === "local") {
        get(".ps-badge").textContent = say("本地模拟验证", "Local validation");
        document.title = say("HYPE · 本地模拟回放", "HYPE · Local replay");
      }
      rows = sequence(data.frames);
      node.dataset.total = String(rows.length);
      if (!rows.length) {
        get(".ps-progress").textContent = say("暂无回放", "No frames");
        return;
      }
      jump(motion.matches);
      resize();
    } catch {
      get(".ps-progress").textContent = say("回放不可用", "Replay unavailable");
    }
  }

  new ResizeObserver(resize).observe(node);
  window.addEventListener("resize", resize);
  resize();
  readDepth();
  setInterval(readDepth, 15000);
  start();
})();
