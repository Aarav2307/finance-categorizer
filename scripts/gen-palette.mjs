// Generate the archive-pigment palette in LCh: even hue spacing, lightness
// tuned per-pigment to the darkest AA-passing value. Hand-picking 15 hexes
// that satisfy 3 contrast constraints + 105 pairwise distances doesn't work;
// deriving them does.
const lab2rgb = ([L,a,b]) => {
  const fy=(L+16)/116, fx=fy+a/500, fz=fy-b/200
  const inv=t=>t>6/29?t*t*t:3*(6/29)**2*(t-4/29)
  let x=0.95047*inv(fx), y=1*inv(fy), z=1.08883*inv(fz)
  let r= x*3.2406+y*-1.5372+z*-0.4986, g= x*-0.9689+y*1.8758+z*0.0415, bl= x*0.0557+y*-0.2040+z*1.0570
  const gam=c=>{c=c<=0.0031308?12.92*c:1.055*Math.pow(c,1/2.4)-0.055;return Math.max(0,Math.min(1,c))}
  return [gam(r),gam(g),gam(bl)].map(v=>Math.round(v*255))
}
const lch2lab = ([L,C,h]) => [L, C*Math.cos(h*Math.PI/180), C*Math.sin(h*Math.PI/180)]
const toHex = rgb => '#'+rgb.map(v=>v.toString(16).padStart(2,'0')).join('')
const hexToRgb = h => { h=h.replace('#',''); return [parseInt(h.slice(0,2),16),parseInt(h.slice(2,4),16),parseInt(h.slice(4,6),16)] }
const lum = ([r,g,b]) => { const f=c=>{c/=255;return c<=0.03928?c/12.92:Math.pow((c+0.055)/1.055,2.4)}; return 0.2126*f(r)+0.7152*f(g)+0.0722*f(b) }
const ratio = (fg,bg) => { const L1=lum(hexToRgb(fg)),L2=lum(hexToRgb(bg)); const [hi,lo]=L1>L2?[L1,L2]:[L2,L1]; return (hi+0.05)/(lo+0.05) }
const composite = (fg,bg,a) => { const [fr,fg_,fb]=hexToRgb(fg),[br,bg_,bb]=hexToRgb(bg); const m=(f,b)=>Math.round(f*a+b*(1-a)); const t=n=>n.toString(16).padStart(2,'0'); return `#${t(m(fr,br))}${t(m(fg_,bg_))}${t(m(fb,bb))}` }
function rgb2lab(rgb){
  let [r,g,b]=rgb.map(v=>{v/=255;return v>0.04045?Math.pow((v+0.055)/1.055,2.4):v/12.92})
  let x=(r*0.4124+g*0.3576+b*0.1805)/0.95047, y=(r*0.2126+g*0.7152+b*0.0722), z=(r*0.0193+g*0.1192+b*0.9505)/1.08883
  const f=t=>t>0.008856?Math.cbrt(t):(7.787*t+16/116)
  return [116*f(y)-16, 500*(f(x)-f(y)), 200*(f(y)-f(z))]
}
const dE=(a,b)=>{const A=rgb2lab(hexToRgb(a)),B=rgb2lab(hexToRgb(b));return Math.hypot(A[0]-B[0],A[1]-B[1],A[2]-B[2])}

const CARD='#faf9f7', PAPER='#eceae5', ACCENT='#1f3a5f'
// Pills don't sit on the bare card — they sit on table rows, half of which
// carry the zebra wash rgba(26,29,38,0.025). Solving against the card alone
// lands pigments ~0.05 short of AA on exactly those rows.
const ZEBRA = composite('#1a1d26', CARD, 0.025)

// Hue assignment: semantically sensible where convention exists (money=green,
// health=red, transport=blue), otherwise spaced to maximise distance.
const HUES = {
  Income:              145,  // green — convention
  Groceries:           125,  // yellow-green
  Utilities:           175,  // verdigris
  Subscriptions:       205,  // cyan-slate
  Transport:           240,  // blue
  Housing:             275,  // indigo
  Entertainment:       310,  // plum
  Transfers:           340,  // mulberry
  Health:                5,  // carmine — convention
  'Credit Card Bill':   25,  // brick
  Dining:               45,  // rust
  Shopping:             65,  // ochre
  Education:            90,  // olive
  Other:                40,  // umber (low chroma, so it won't fight Dining)
  Zelle:               250,  // graphite (low chroma)
}
const CHROMA = { Zelle: 8, Other: 14 }  // neutrals stay quiet on purpose

// For each hue, walk L down from a per-pigment ceiling until it passes AA on
// its own tint AND on paper. AA alone would land every pigment at nearly the
// same lightness, leaving hue as the only separator; pushing alternates deeper
// gives adjacent hues a second axis of difference.
function solve(hue, chroma, ceiling) {
  for (let L = ceiling; L >= 20; L -= 0.5) {
    const hex = toHex(lab2rgb(lch2lab([L, chroma, hue])))
    const onTint  = ratio(hex, composite(hex, ZEBRA, 0.15))
    const onCard  = ratio(hex, CARD)
    const onPaper = ratio(hex, PAPER)
    if (onTint >= 4.6 && onCard >= 4.6 && onPaper >= 4.6) return hex
  }
  return null
}

// Walk the ring in hue order and alternate the lightness ceiling, so each
// pigment's nearest neighbours in hue sit at a different depth.
const byHue = Object.entries(HUES).sort((a,b) => a[1] - b[1])
const P = {}
byHue.forEach(([name, hue], i) => {
  const ceiling = i % 2 === 0 ? 58 : 40
  P[name] = solve(hue, CHROMA[name] ?? 38, ceiling)
})

console.log('export const CATEGORY_COLORS = {')
const pad = Math.max(...Object.keys(P).map(k => (k.includes(' ') ? k.length+2 : k.length)))
for (const [n,h] of Object.entries(P)) {
  const key = n.includes(' ') ? `'${n}':` : `${n}:`
  console.log(`  ${key.padEnd(pad+2)} '${h}',`)
}
console.log('}\n')

let bad = 0
for (const [n,hex] of Object.entries(P)) {
  const t=ratio(hex,composite(hex,ZEBRA,0.15)), c=ratio(hex,CARD), p=ratio(hex,PAPER)
  if (t<4.5||c<4.5||p<4.5) { bad++; console.log(`AA FAIL ${n} tint ${t.toFixed(2)} card ${c.toFixed(2)} paper ${p.toFixed(2)}`) }
}
console.log(bad ? '' : 'AA: all 15 pass on tint, card, and paper')

const nearAccent = Object.entries(P).map(([n,h])=>[n,dE(h,ACCENT)]).filter(([,d])=>d<25).sort((a,b)=>a[1]-b[1])
console.log(nearAccent.length ? 'NEAR ACCENT: '+nearAccent.map(([n,d])=>`${n} ${d.toFixed(1)}`).join(', ') : 'Accent separation: all > 25')

const k=Object.keys(P), pairs=[]
for(let i=0;i<k.length;i++)for(let j=i+1;j<k.length;j++)pairs.push([k[i],k[j],dE(P[k[i]],P[k[j]])])
pairs.sort((a,b)=>a[2]-b[2])
console.log('Closest pairs:')
pairs.slice(0,5).forEach(([a,b,d])=>console.log(`  ${d.toFixed(1).padStart(5)}  ${a} <-> ${b}`))
