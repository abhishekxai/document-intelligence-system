'use strict';

// Animated diagram of the retrieval pipeline in rag.py. Keep the labels in step with that code.
const pipeline = (() => {
  const root = document.querySelector('#flow');
  const steps = [...document.querySelectorAll('#how [data-step]')];
  const NS = 'http://www.w3.org/2000/svg';
  const STEP_MS = 2800;
  const TRAVEL_MS = 1250;
  const DOTS = 3;

  // Each position is [center x, center y, width, height].
  const nodes = {
    file: {title:'Your file', sub:'PDF, Word, CSV', wide:[66,146,104,60], tall:[180,68,170,50]},
    extract: {title:'Extract text', sub:'pages and tables', wide:[204,146,104,60], tall:[180,146,170,50]},
    p1: {title:'Passage 1', short:'P1', wide:[348,68,112,36], tall:[54,226,72,34]},
    p2: {title:'Passage 2', short:'P2', wide:[348,120,112,36], tall:[138,226,72,34]},
    p3: {title:'Passage 3', short:'P3', wide:[348,172,112,36], tall:[222,226,72,34]},
    p4: {title:'Passage 4', short:'P4', wide:[348,224,112,36], tall:[306,226,72,34]},
    w1: {title:'refund · 30 · days', short:'refund', kind:'word', wide:[496,68,124,36], tall:[54,298,72,34]},
    w2: {title:'invoice · total', short:'invoice', kind:'word', wide:[496,120,124,36], tall:[138,298,72,34]},
    w3: {title:'delivery · friday', short:'delivery', kind:'word', wide:[496,172,124,36], tall:[222,298,72,34]},
    w4: {title:'support · email', short:'support', kind:'word', wide:[496,224,124,36], tall:[306,298,72,34]},
    index: {title:'Keyword index', sub:'held in memory', kind:'store', wide:[650,146,112,92], tall:[180,392,150,76]},
    question: {title:'Your question', sub:'“What is the refund period?”', kind:'ask', wide:[104,376,180,60], tall:[128,532,196,50]},
    terms: {title:'Key words', sub:'refund · period', kind:'ask', wide:[318,376,140,60], tall:[128,610,196,50]},
    search: {title:'BM25 search', sub:'scores every passage', wide:[636,376,140,60], tall:[128,688,196,50]},
    top: {title:'Top passages', sub:'up to 6 best matches', wide:[636,530,140,60], tall:[128,766,196,50]},
    web: {title:'Web results', sub:'if turned on', kind:'optional', wide:[448,440,124,44], tall:[298,844,96,46]},
    prompt: {title:'Question + passages', sub:'sent as one prompt', kind:'prompt', wide:[448,530,164,60], tall:[128,844,196,50]},
    claude: {title:'Claude', sub:'Haiku 5.5', kind:'model', wide:[270,530,112,60], tall:[128,922,196,50]},
    answer: {title:'Answer', sub:'streamed, with sources', kind:'answer', wide:[104,530,152,60], tall:[128,1000,196,50]}
  };
  const four = (from, to) => [1,2,3,4].map(n => [from.replace('#',n), to.replace('#',n)]);
  const stages = [
    [['file','extract']],
    four('extract','p#'),
    four('p#','w#'),
    four('w#','index'),
    [['question','terms']],
    [['terms','search'],['index','search']],
    [['search','top']],
    [['top','prompt'],['web','prompt']],
    [['prompt','claude']],
    [['claude','answer']]
  ];
  const groups = {
    wide: {size:[720,588], boxes:[['1','When you upload',0,0,720,262],['2','When you ask',0,292,720,296]]},
    tall: {size:[360,1048], boxes:[['1','When you upload',0,0,360,446],['2','When you ask',0,470,360,578]]}
  };
  // Every other connection runs sideways in the wide layout and downwards in the tall one.
  const turned = {
    wide: new Set(['index>search','search>top','web>prompt']),
    tall: new Set(['web>prompt'])
  };

  let layout, edges = [], drawn = {}, elapsed = 0, last = 0, frame = 0;
  let visible = false, paused = false, untouched = true;

  function make(tag, attributes, parent, text) {
    const el = document.createElementNS(NS,tag);
    for (const [key,value] of Object.entries(attributes)) el.setAttribute(key,value);
    if (text !== undefined) el.textContent = text;
    parent.append(el);
    return el;
  }
  function route(from, to) {
    const [ax,ay,aw,ah] = nodes[from][layout];
    const [bx,by,bw,bh] = nodes[to][layout];
    const key = from + '>' + to;
    if (layout === 'tall' && key === 'index>search') {
      const x = 332;
      return `M${ax + aw / 2} ${ay}H${x - 14}Q${x} ${ay} ${x} ${ay + 14}V${by - 14}Q${x} ${by} ${x - 14} ${by}H${bx + bw / 2 + 5}`;
    }
    if ((layout === 'wide') !== turned[layout].has(key)) {
      const way = Math.sign(bx - ax);
      const x1 = ax + way * aw / 2, x2 = bx - way * (bw / 2 + 5), middle = (x1 + x2) / 2;
      return `M${x1} ${ay}C${middle} ${ay} ${middle} ${by} ${x2} ${by}`;
    }
    const y1 = ay + ah / 2, y2 = by - bh / 2 - 5, middle = (y1 + y2) / 2;
    return `M${ax} ${y1}C${ax} ${middle} ${bx} ${middle} ${bx} ${y2}`;
  }
  function drawNode(svg, key) {
    const node = nodes[key];
    const [x,y,w,h] = node[layout];
    const el = make('g',{class:'node ' + (node.kind || '')},svg);
    if (node.kind === 'store') {
      const left = x - w / 2, right = x + w / 2, top = y - h / 2 + 9, bottom = y + h / 2 - 9;
      make('path',{class:'shape',d:`M${left} ${top}V${bottom}A${w / 2} 9 0 0 0 ${right} ${bottom}V${top}`},el);
      make('ellipse',{class:'shape lid',cx:x,cy:top,rx:w / 2,ry:9},el);
    } else make('rect',{class:'shape',x:x - w / 2,y:y - h / 2,width:w,height:h,rx:h < 40 ? 9 : 13},el);
    const shift = node.kind === 'store' ? 7 : 0;
    const title = layout === 'tall' && node.short || node.title;
    make('text',{class:'title',x,y:y + shift + (node.sub ? -3 : 4.5)},el,title);
    if (node.sub) make('text',{class:'sub',x,y:y + shift + 14},el,node.sub);
    drawn[key] = el;
  }
  function build(next) {
    layout = next;
    drawn = {};
    const {size:[width,height], boxes} = groups[layout];
    root.replaceChildren();
    root.dataset.layout = layout;
    const svg = make('svg',{viewBox:`0 0 ${width} ${height}`,role:'img','aria-labelledby':'flowTitle'},root);
    make('title',{id:'flowTitle'},svg,'Pipeline from an uploaded file to a keyword index, and from your question to an answer. The steps are listed below.');
    const arrow = make('marker',{id:'arrow',viewBox:'0 0 8 8',refX:5,refY:4,markerWidth:6,markerHeight:6,orient:'auto'},make('defs',{},svg));
    make('path',{d:'M1 1l5 3-5 3',class:'arrow'},arrow);
    for (const [number,label,x,y,w,h] of boxes) {
      make('rect',{class:'zone',x:x + .5,y:y + .5,width:w - 1,height:h - 1,rx:18},svg);
      make('text',{class:'zone-label',x:x + 18,y:y + 27},svg,number + '  ' + label);
    }
    edges = stages.flatMap((pairs,stage) => pairs.map(([from,to]) => {
      const tone = stage < 4 || from === 'index' ? 'ingest' : stage < 6 ? 'ask' : stage < 9 ? 'evidence' : 'reply';
      const path = make('path',{class:'edge ' + tone,d:route(from,to),'marker-end':'url(#arrow)'},svg);
      return {from, to, stage, tone, path, length:path.getTotalLength()};
    }));
    Object.keys(nodes).forEach(key => drawNode(svg,key));
    for (const edge of edges) {
      edge.dots = Array.from({length:DOTS},() => make('circle',{class:'dot ' + edge.tone,r:3.6},svg));
    }
    draw();
  }
  function draw() {
    const stage = Math.floor(elapsed / STEP_MS) % stages.length;
    const time = elapsed % STEP_MS;
    // Without motion, show the finished pipeline until someone picks a step.
    const complete = paused && untouched;
    const lit = new Set(), now = new Set();
    for (const edge of edges) {
      const live = !complete && edge.stage === stage;
      const reached = complete || edge.stage < stage || live;
      edge.path.classList.toggle('on',reached);
      edge.path.classList.toggle('live',live);
      if (reached) lit.add(edge.from);
      if (complete || edge.stage < stage || (live && time > TRAVEL_MS * .8)) {
        lit.add(edge.to);
        if (live) now.add(edge.to);
      }
      edge.dots.forEach((dot,i) => {
        const travelled = time / TRAVEL_MS - i / DOTS;
        const show = live && travelled >= 0;
        dot.style.opacity = show ? Math.min(1,Math.sin((travelled % 1) * Math.PI) * 2.2) : 0;
        if (!show) return;
        const point = edge.path.getPointAtLength((travelled % 1) * edge.length);
        dot.setAttribute('cx',point.x);
        dot.setAttribute('cy',point.y);
      });
    }
    for (const [key,el] of Object.entries(drawn)) {
      el.classList.toggle('lit',lit.has(key));
      el.classList.toggle('now',now.has(key));
    }
    steps.forEach((step,i) => {
      if (!complete && i === stage) step.setAttribute('aria-current','step');
      else step.removeAttribute('aria-current');
    });
  }
  function tick(time) {
    // Skip the gap after the browser tab was in the background.
    elapsed = (elapsed + Math.min(time - last,100)) % (STEP_MS * stages.length);
    last = time;
    draw();
    frame = requestAnimationFrame(tick);
  }
  function sync() {
    cancelAnimationFrame(frame);
    if (!visible || !layout) return;
    if (paused) return draw();
    untouched = false;
    last = performance.now();
    frame = requestAnimationFrame(tick);
  }
  steps.forEach((step,i) => step.onclick = () => {
    untouched = false;
    // Start partway in, so a paused diagram still shows data on the move.
    elapsed = i * STEP_MS + (paused ? TRAVEL_MS * .9 : 0);
    draw();
  });
  // Measure the parent, because the tall layout narrows the diagram itself.
  new ResizeObserver(([entry]) => {
    const width = entry.contentRect.width;
    if (!width) return;
    const next = width < 680 ? 'tall' : 'wide';
    if (next !== layout) {
      build(next);
      sync();
    }
  }).observe(root.parentElement);

  return {
    show(value) {
      if (value && !visible) elapsed = 0;
      visible = value;
      sync();
    },
    pause(value) {
      paused = value;
      sync();
    }
  };
})();
