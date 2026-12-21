const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require.resolve('../public/assets/js/course-art.js'), 'utf8');
const { draw, design, figures, colors } = vm.runInNewContext(source + '\nCourseArt');

assert.equal(Object.keys(figures).length, 36);
assert.equal(Object.keys(colors).length, 8);
for (const [key, [label]] of Object.entries(figures)) {
  assert.equal(design(label).figure, key, label);
  const art = new Set();
  for (const density of [1, 2, 3]) {
    const style = { figure: key, variant: 5648, lineArt: { angle: 35, overlay: '', density } };
    const svg = draw(style);
    assert.match(svg, /^<svg.*<\/(?:g)><\/svg>$/);
    assert.doesNotMatch(svg, /NaN|Infinity|undefined|script/);
    assert.equal(draw(JSON.parse(JSON.stringify(style))), svg);
    art.add(svg);
  }
  assert.equal(art.size, 3, label);
}
for (const [key, [label]] of Object.entries(colors)) assert.equal(design('', label).color, key);
assert.equal(design('机器学习 Machine Learning').figure, 'neural');
assert.equal(design('数学分析 Mathematical Analysis').figure, 'wave');
assert.equal(design('电磁学 Electromagnetism').figure, 'field');
assert.equal(design('数据结构 Data Structures').figure, 'stack');
const prompt = '墨绿，双螺旋叠加网格，细密，逆时针旋转 15 度';
const first = design('生物', prompt);
assert.equal(first.color, 'pine');
assert.equal(first.figure, 'helix');
assert.deepEqual({ ...first.lineArt }, { overlay: 'lattice', density: 3, angle: -15 });
const second = design('生物', 'navy, sparse, rotate 270 deg', first);
assert.equal(second.color, 'ocean');
assert.deepEqual({ ...second.lineArt }, { overlay: 'lattice', density: 1, angle: -90 });
assert.notEqual(draw(first), draw(design('生物', prompt, first, true)));
assert.notEqual(design('', '', first, true).figure, first.figure);
assert.doesNotMatch(draw(design('test', '<script>alert()</script>')), /script/);
console.log('36 motifs × 3 densities, colors, matching, rotation, layers and regeneration OK');