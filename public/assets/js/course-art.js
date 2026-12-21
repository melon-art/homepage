// The browser draws every motif locally. Only the selected identifiers and numbers are saved.
const CourseArt = (() => {
  'use strict';
  const colors = {
    pine: ['墨绿', /墨绿|松绿|深绿|pine|dark green/],
    clay: ['砖红', /砖红|陶土|橙|clay|orange|brick/],
    teal: ['青碧', /青|teal|cyan/],
    ocean: ['深蓝', /蓝|blue|navy/],
    ochre: ['赭金', /金|黄|棕|gold|yellow|ochre/],
    slate: ['灰紫', /紫|灰|slate|purple|gr[ae]y/],
    moss: ['苔绿', /绿|green|moss/],
    wine: ['酒红', /红|酒|red\b|wine/]
  };
  // Specific subjects precede broader keywords when two matches start together.
  const figures = {
    helix: ['双螺旋', /双螺旋|遗传|生物|dna|helix|biolog/],
    spiral: ['螺旋线', /螺旋|旋臂|spiral/],
    fourier: ['傅里叶谱', /傅里叶|频谱|谱线|fourier|spectrum/],
    interference: ['干涉纹', /干涉|衍射|interference|diffraction/],
    lens: ['透镜光路', /透镜|光学|lens|optics/],
    pendulum: ['单摆', /单摆|摆锤|经典力学|理论力学|pendulum|classical mechanics/],
    coil: ['弹簧', /弹簧|线圈|振动|coil|spring|oscillat/],
    prism: ['棱镜', /棱镜|色散|prism|dispersion/],
    galaxy: ['星系', /星系|银河|宇宙|galaxy|cosmolog/],
    globe: ['经纬球', /地球|球面|经纬|地理|globe|sphere|geograph/],
    contour: ['等高线', /等高|地形|地质|拓扑|contour|topo/],
    rose: ['玫瑰线', /玫瑰|花瓣|极坐标|rose|polar/],
    lissajous: ['李萨如图形', /李萨如|李沙育|lissajous/],
    conic: ['圆锥曲线', /圆锥|抛物|解析几何|conic|parabola|analytic geometry/],
    polygon: ['多边形', /多边形|几何|polygon|geometry/],
    fractal: ['分形三角', /分形|谢尔宾斯基|fractal|sierpinski/],
    neural: ['神经网络', /神经网络|机器学习|深度学习|人工智能|neural|machine learning|deep learning|artificial intelligence/],
    circuit: ['集成电路', /芯片|电路|电子技术|计算机组成|circuit|processor|chip/],
    database: ['数据库', /数据库|数据库系统|database|sql\b/],
    binary: ['二进制', /二进制|编码|信息论|binary|coding|information theory/],
    histogram: ['直方图', /直方|柱状|经济|histogram|economic/],
    scatter: ['散点回归', /散点|回归|数据分析|scatter|regression|data analysis/],
    honeycomb: ['蜂窝晶格', /蜂窝|六边形|晶格|固体物理|材料|honeycomb|hexagon|crystal|solid state/],
    molecule: ['分子结构', /分子|化学|molecul|chemistry/],
    mesh: ['曲面网格', /曲面|网面|数值|mesh|numerical/],
    flow: ['流线', /微分方程|流体|流线|flow|fluid|differential equation/],
    field: ['电磁场', /磁|电场|电力|field|magnet/],
    orbits: ['行星轨道', /轨道|行星|原子|物理|天文|orbit|physics|atom|astronom/],
    tree: ['二叉树', /树|程序|算法|tree|program|algorithm/],
    bell: ['钟形曲线', /概率|统计|正态|钟形|bell|probab|statist/],
    lattice: ['立体网格', /立体网格|网格|矩阵|立方|代数|grid|cube|algebra|matrix/],
    rings: ['圆环', /圆环|圆|环形|复变|rings?\b|circle|complex/],
    stack: ['层叠方块', /层叠|堆栈|数据结构|stack|data structure/],
    signal: ['正弦波', /信号|正弦|声波|signal|sine/],
    graph: ['图论网络', /离散|图论|网络|graph|discrete|network/],
    wave: ['波浪线', /波浪|曲线|分析|波纹|微积分|wave|calculus|analysis/]
  };
  const choose = (map, index) => Object.keys(map)[index % Object.keys(map).length];
  function matches(map, input) {
    let rest = input.toLowerCase();
    const result = [];
    // Remove matched phrases to avoid also matching "网络" inside "神经网络".
    for (const [key, [label, pattern]] of Object.entries(map)) {
      const exact = rest.indexOf(label);
      const hit = pattern.exec(rest);
      if (exact < 0 && !hit) continue;
      const pos = exact >= 0 ? exact : hit.index;
      const length = exact >= 0 ? label.length : hit[0].length;
      result.push({ key, pos });
      rest = rest.slice(0, pos) + ' '.repeat(length) + rest.slice(pos + length);
    }
    return result.sort((a, b) => a.pos - b.pos).map(item => item.key);
  }

  function design(subject, request = '', current = null, random = false) {
    let seed = 0;
    for (const ch of subject) seed = (seed * 31 + ch.codePointAt(0)) >>> 0;
    const input = request.normalize('NFKC').toLowerCase();
    const names = matches(figures, input);
    const pickedColor = matches(colors, input)[0];
    const rotation = input.match(/(?:旋转|倾斜|角度|rotate|rotation|angle)\s*[:：]?\s*([+-]?\d+)|([+-]?\d+)\s*(?:°|度|deg)/);
    let angle = rotation ? Number(rotation[1] || rotation[2]) % 360 || 0 : 0;
    if (/逆时针|counterclockwise|anticlockwise/.test(input)) angle = -Math.abs(angle);
    if (angle > 180) angle -= 360;
    if (angle < -180) angle += 360;
    const adjust = request && !names.length && !random && current?.lineArt;
    const density = /密集|细密|浓密|密度高|高密|dense|fine|紧密|稠密/.test(input) ? 3 :
      /稀疏|疏朗|简洁|低密|密度低|sparse|minimal|疏松/.test(input) ? 1 :
      /适中|普通|medium/.test(input) ? 2 : adjust?.density || 2;
    let variant = request || random ? 1 + Math.floor(Math.random() * 9999) : 0;
    if (variant && variant % 7 === current?.variant % 7) variant = variant % 9999 + 1;
    let figure = names[0] || (request && current?.figure) || matches(figures, subject)[0] ||
      choose(figures, Math.floor(seed / 7));
    if (random && !names.length) {
      const other = Object.keys(figures).filter(key => key !== current?.figure);
      figure = other[variant % other.length];
    }
    return {
      figure, variant,
      color: pickedColor || (random ? choose(colors, variant) : request && current?.color) || choose(colors, seed),
      lineArt: {
        angle: rotation || !variant ? angle : adjust?.angle ?? (variant % 13 - 6) * 2,
        density, overlay: names[1] || adjust?.overlay || ''
      }
    };
  }

  const tau = 2 * Math.PI;
  const repeat = (n, draw) => Array.from({ length: n }, (_, i) => draw(i)).join('');
  const line = (x, y, u, v) => '<path d="M' + [x, y] + 'L' + [u, v] + '"/>';
  const dot = (x, y, r = 2) => '<circle cx="' + x + '" cy="' + y + '" r="' + r + '" fill="currentColor"/>';
  const curve = (n, point) => '<path d="M' + repeat(n + 1, i => point(i / n).map(x => +x.toFixed(2)).join(',') + ' ') + '"/>';
  const spin = (a, path) => '<g transform="rotate(' + a + ' 100 58)">' + path + '</g>';
  const polygon = (x, y, sides, r, a = 0) => curve(sides, t =>
    [x + r * Math.cos(tau * t + a), y + r * Math.sin(tau * t + a)]);

  function motifs(density, variant) {
    const count = (n) => Math.max(2, Math.round(n * [0, .62, 1, 1.45][density]));
    const fan = (n, draw) => repeat(count(n), i => draw(i * (n - 1) / (count(n) - 1)));
    const phase = (variant % 17) / 17;
    const levels = density + 2;
    return {
      wave: () => fan(15, i => `<path d="M4 ${78-i*2} C64 ${78+i*4} 80 ${-62+i*6} 136 ${28+i*2} S190 ${59+i*2} 202 ${44+i*2}"/>`),
      lattice: () => fan(11, i => `<path d="M${24+9*i} ${33-2.4*i}l60 57M${24+6*i} ${33+5.7*i}l90 -24"/>`) + '<path d="M24 33v22l60 57 90-24V66M84 90v22"/>',
      orbits: () => fan(9, i => `<ellipse cx="100" cy="58" rx="83" ry="25" transform="rotate(${i*9-36} 100 58)"/>`) + '<circle cx="100" cy="58" r="6" fill="currentColor"/>',
      tree: () => repeat(levels, level => repeat(2 ** level, i => {
        const step = 180 / 2 ** level, h = 96 / levels;
        return `<path d="M${10+step*(i+.25)} ${9+(level+1)*h}l${step/4} -${h} ${step/4} ${h}"/>`;
      })) + repeat(2 ** levels, i => dot(10+(i+.5)*180/(2 ** levels), 105, levels > 4 ? 1.8 : 2.5)),
      bell: () => fan(13, i => `<path d="M4 98 C${96-i*6} 98 ${60+i*3} ${68-i*5} 100 ${68-i*5} S${104+i*6} 98 196 98"/>`),
      graph: () => fan(10, i => `<path d="M36 ${9+i*11}L164 9M36 ${9+i*11}L164 108M36 9L164 ${9+i*11}M36 108L164 ${9+i*11}"/>`),
      mesh: () => fan(13, i => `<path d="M12 ${16+i*6}Q100 ${166-i*18} 188 ${16+i*6}M${12+i*14.67} 16Q${188-i*14.67} 57 ${12+i*14.67} 88"/>`),
      field: () => fan(15, i => `<path d="M44 58C${44-Math.abs(i-7)*9} ${10*i-12} ${156+Math.abs(i-7)*9} ${10*i-12} 156 58"/>`),
      rings: () => repeat(count(20), i => `<circle cx="124" cy="58" r="32" transform="rotate(${360*i/count(20)} 100 58)"/>`),
      stack: () => fan(8, i => `<path d="M34 ${32+i*7}l66 -27 66 27 -66 27Z"/>`),
      flow: () => fan(15, i => `<path d="M0 ${15+i*6}C80 ${-64+i*10} 120 ${174-i*8} 200 ${96-i*6}"/>`),
      signal: () => fan(8, i => `<path d="M0 56q25 ${-15-i*11} 50 0t50 0 50 0 50 0"/>`),
      helix: () => {
        const strand = (t, side) => [10 + t * 180, 58 + side * 36 * Math.cos((t * 2 + phase) * tau)];
        return curve(100, t => strand(t, 1)) + curve(100, t => strand(t, -1)) +
          fan(34, i => line(...strand(i / 33, 1), ...strand(i / 33, -1)));
      },
      spiral: () => curve(300, t => [100 + 80*t*Math.cos(tau*(count(7)*t+phase)), 58 + 50*t*Math.sin(tau*(count(7)*t+phase))]),
      fourier: () => fan(37, i => {
        const h = 6 + 76 * Math.exp(-(((i - 18) / 9) ** 2)) * (.3 + .7 * Math.abs(Math.cos(i * .51 + phase)));
        return line(10+5*i, 101, 10+5*i, 101-h) + dot(10+5*i, 101-h, 1.4);
      }) + line(4, 101, 196, 101),
      interference: () => fan(11, i => repeat(2, j => polygon(61+78*j, 58, 64, 5+i*4.7))),
      lens: () => '<path d="M100 5Q64 58 100 111Q136 58 100 5Z"/>' +
        fan(12, i => line(6, 16+i*7.6, 100, 16+i*7.6) + line(100, 16+i*7.6, 194, 84-i*4.7)),
      pendulum: () => fan(11, i => {
        const a = (i - 5)*.205;
        const x = 100 + 93*Math.sin(a), y = 10 + 93*Math.cos(a);
        return line(100, 10, x, y) + dot(x, y, 3.6);
      }) + dot(100, 10, 3),
      coil: () => curve(440, t => [20+160*t+14*Math.cos(tau*t*count(12)), 58+38*Math.sin(tau*t*count(12))]),
      prism: () => polygon(100, 68, 3, 63, -Math.PI/2) + line(5, 82, 75, 48) +
        fan(11, i => line(75, 48, 126+i*.8, 50+i*1.4) + line(126+i*.8, 50+i*1.4, 195, 57+i*4.8)),
      galaxy: () => repeat(3, arm => repeat(count(65), i => {
        const t = i/count(65), a = tau*(arm/3+t*.85+phase) + Math.sin(71*i)*.1;
        return dot(100+88*t*Math.cos(a), 58+51*t*Math.sin(a), 1.8-t);
      })) + dot(100, 58, 4),
      globe: () => spin(-22, fan(8, i => '<ellipse cx="100" cy="58" rx="' + (2+7*i) + '" ry="51"/>') +
        fan(11, i => '<ellipse cx="100" cy="' + (13+9*i) + '" rx="' + Math.sqrt(51**2-(9*i-45)**2) + '" ry="5"/>')),
      contour: () => fan(11, i => curve(84, t => {
        const a = tau*t, r = (1+.16*Math.sin(3*a+phase*5)+.08*Math.cos(5*a+i*.2))*(.13+i*.085);
        return [100+78*r*Math.cos(a), 58+45*r*Math.sin(a)];
      })),
      rose: () => curve(420, t => {
        const a = tau*t, r = Math.cos((density*2+2)*a+phase*tau);
        return [100+72*r*Math.cos(a), 58+52*r*Math.sin(a)];
      }),
      lissajous: () => curve(400, t => [100+83*Math.sin(tau*(density*2+1)*t+phase*2+.4), 58+47*Math.sin(tau*(density*2+2)*t)]),
      conic: () => fan(13, i => curve(50, t => [10+t*180, 10+88*(2*t-1)**2*(.1+i*.075)+i*.55])),
      polygon: () => fan(14, i => polygon(100, 58, 5+variant%4, 54-3*i, i*(.1+.16*phase))),
      fractal: () => {
        function triangle(x, y, w, depth) {
          if (!depth) return '<path d="M' + [x,y] + 'l' + [w/2,w*.57] + 'h-' + w + 'Z"/>';
          return triangle(x,y,w/2,depth-1) + triangle(x-w/4,y+w*.285,w/2,depth-1) +
            triangle(x+w/4,y+w*.285,w/2,depth-1);
        }
        return triangle(100, 7, 178, density+1);
      },
      neural: () => {
        const layers = [density+1, density+3, density+2, 2];
        const node = (j,i) => [16+j*56, 58+88*(i/(layers[j]-1)-.5)];
        return layers.map((n,j) => repeat(n, i => (j ? repeat(layers[j-1], k =>
          line(...node(j-1,k), ...node(j,i))) : '') + dot(...node(j,i), 3.2))).join('');
      },
      circuit: () => '<path d="M68 26h64v64H68Z M78 36h44v44H78Z"/>' +
        repeat(4, j => spin(j*90, fan(8, i => {
          const x = 74+i*7.4, y = 18-i%3*4;
          return line(x,26,x,y) + dot(x,y,1.7);
        }))) + repeat(2,j => spin(180*j, fan(6, i => '<path d="M68 ' + (32+10*i) + 'h-20l-18 ' + (8*i-20) + 'H7"/>'))),
      database: () => '<path d="M36 21v74M164 21v74"/>' +
        fan(6, i => '<ellipse cx="100" cy="' + (21+14.8*i) + '" rx="64" ry="14"/>'),
      binary: () => repeat(5, row => repeat(count(12), col => {
        const x = 13+174*col/(count(12)-1), y = 14+row*22;
        return Math.sin(4*row+col*7+phase*45) > 0 ? line(x,y-7,x,y+7) :
          '<ellipse cx="' + x + '" cy="' + y + '" rx="3.4" ry="7"/>';
      })),
      histogram: () => repeat(count(15), i => {
        const w = 178/count(15), h = 85*Math.exp(-((((i+.5)/count(15)-.5)*3.5)**2));
        return '<rect x="' + (12+i*w) + '" y="' + (101-h) + '" width="' + (w-2) + '" height="' + h + '"/>';
      }) + line(5,101,195,101),
      scatter: () => line(8,92,192,24) + fan(55, i =>
        dot(11+i*3.25, 91-i*1.2 + Math.sin(i*5+phase*50)*Math.cos(i*9)*23, 1.65)),
      honeycomb: () => {
        const r = 60/(density+2);
        return repeat(density+1, j => repeat(2*density+3, i =>
          polygon(100+(i-density-1)*1.5*r, 58+(j-density/2+(i%2-.5)*.5)*1.732*r, 6, r)));
      },
      molecule: () => repeat(density+1, i => {
        const r = density === 3 ? 28 : 32, x = 100 + (i-density/2)*r*Math.sqrt(3);
        return polygon(x,58,6,r,Math.PI/2) + polygon(x,58,36,15) +
          repeat(2,j => (line(x,58+(j?r:-r),x,58+(j?46:-46)) + dot(x,58+(j?46:-46),3)));
      })
    };
  }

  function draw({figure, variant, lineArt}) {
    const seed = Number.isInteger(variant) && variant >= 0 && variant <= 9999 ? variant : 0;
    const density = [1,2,3].includes(lineArt?.density) ? lineArt.density : 2;
    const art = motifs(density, seed);
    const main = Object.hasOwn(art, figure) ? art[figure]() : art.wave();
    const overlay = Object.hasOwn(art, lineArt?.overlay) ? art[lineArt.overlay]() : '';
    const angle = Number.isInteger(lineArt?.angle) ? lineArt.angle : seed ? (seed % 11 - 5) * 3 : 0;
    const rad = angle * Math.PI / 180;
    const fit = 1 / (.86*Math.abs(Math.cos(rad)) + 1.55*Math.abs(Math.sin(rad)));
    const scale = lineArt ? Math.min(1, fit) * (seed ? .89 + seed%7*.018 : 1) :
      seed ? .84 + (seed%5)*.025 : 1;
    const layers = overlay ? '<g opacity=".42">' + overlay + '</g><g transform="translate(15 8.7) scale(.85)">' + main + '</g>' : main;
    const transform = 'translate(100 58) rotate(' + angle + ') scale(' + scale + ') translate(-100 -58)';
    const width = lineArt ? (density === 3 ? .88 : 1.15) / Math.sqrt(scale) : 1.1;
    return '<svg aria-hidden="true" viewBox="0 0 200 116" fill="none" stroke="currentColor" stroke-width="' +
      width + '"><g transform="' + transform + '">' + layers + '</g></svg>';
  }
  return { colors, figures, design, draw };
})();
