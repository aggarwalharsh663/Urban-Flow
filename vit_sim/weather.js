/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

/* Rain and camera-lens effects for the VIT simulation. Artwork: blender/build_rain.py
 *   rain : 0 dry, 1 light, 2 heavy, 3 monsoon, 4 fog, 5 dense fog, 6 cloudy -> wet roads, reflecting puddles, streaks, splashes, wheel spray, haze
 *   lens : clear | auto | drops | water | fog | focus | dirty (camera views only), strength 0..1
 * Every camera has its own seed, so two cameras never carry the same drops. */
window.__makeWeather = async function (E) {
  const { THREE, scene, renderer, RY } = E;
  const load = (n, o = {}) => new Promise(r => new THREE.TextureLoader().load('assets/' + n, t => { Object.assign(t, o); t.needsUpdate = true; r(t); }, undefined, () => { const t = new THREE.DataTexture(new Uint8Array([128, 128, 0, 255]), 1, 1); t.needsUpdate = true; r(t); }));
  const rep = { wrapS: THREE.RepeatWrapping, wrapT: THREE.RepeatWrapping };
  const [tPud, tSpl, tSpr, tDrop, tId, tDirt] = await Promise.all([load('rain_puddle.jpg', { ...rep, anisotropy: 4 }), load('rain_splash.jpg'), load('rain_spray.jpg'), load('lens_drops.png', rep), load('lens_ids.png', { ...rep, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter, generateMipmaps: false }), load('lens_dirt.jpg')]);

  //            wetness  overcast  puddles  streaks  splashes  haze    fall speed
  const LV = [{ wet: 0, sky: 0, pud: 0, n: 0, spl: 0, fog: 0, v: 7, mist: 0 },
              { wet: .55, sky: .55, pud: .07, n: 2600, spl: 260, fog: .0014, v: 6.5, mist: 0 },
              { wet: .85, sky: .86, pud: .22, n: 8500, spl: 900, fog: .0046, v: 8, mist: 0 },
              { wet: 1, sky: 1, pud: .40, n: 18000, spl: 2000, fog: .0100, v: 9, mist: 0 },
              { wet: .16, sky: .72, pud: 0, n: 0, spl: 0, fog: .0135, v: 7, mist: .85 },   // fog: about 150 m of sight
              { wet: .19, sky: .85, pud: 0, n: 0, spl: 0, fog: .0250, v: 7, mist: 1 },
              { wet: 0, sky: .62, pud: 0, n: 0, spl: 0, fog: 0, v: 7, mist: 0 }];     // dense fog: about 70 m
  const W = { level: 0, lens: 'clear', strength: 1, cur: { ...LV[0] }, reflect: true, night: 0, fogBase: .00021, T: 0 };
  const lerp = (a, b, t) => a + (b - a) * t, cl = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));

  /* ---- wet road: darker asphalt, puddles where the Blender map says water collects, mirror image of the scene ---- */
  const blank = new THREE.DataTexture(new Uint8Array(4), 1, 1); blank.needsUpdate = true;
  const U = { uWet: { value: 0 }, uPud: { value: 0 }, uFall: { value: 0 }, uWT: { value: 0 }, tPud: { value: tPud }, tRefl: { value: blank }, uReflM: { value: new THREE.Matrix4() }, uReflOn: { value: 0 }, uSkyZ: { value: new THREE.Color() }, uSkyH: { value: new THREE.Color() } };
  function wetRoad(m, flat = 1) {
    m.onBeforeCompile = s => {
      Object.assign(s.uniforms, U);
      s.vertexShader = 'varying vec3 vWx;\n' + s.vertexShader.replace('#include <project_vertex>', '#include <project_vertex>\n vWx=(modelMatrix*vec4(transformed,1.)).xyz;');
      s.fragmentShader = `varying vec3 vWx;uniform float uWet,uPud,uFall,uWT,uReflOn;uniform sampler2D tPud,tRefl;uniform mat4 uReflM;uniform vec3 uSkyZ,uSkyH;
      vec2 wH(vec2 p){vec3 q=fract(vec3(p.xyx)*vec3(.1031,.1030,.0973));q+=dot(q,q.yzx+33.33);return fract((q.xx+q.yz)*q.zy);}
      vec2 rings(vec2 p){vec2 g=vec2(0.);for(int k=0;k<2;k++){vec2 q=p*(k==0?2.6:4.1)+float(k)*7.7,i=floor(q);vec2 h=wH(i+float(k)*31.);float t=uWT*1.5+h.x*9.,c=floor(t),f=t-c;vec2 o=.3+.4*wH(i+c*1.7);vec2 d=q-i-o;float r=length(d),w=(r-f*.42)*34.;g+=d/max(r,1e-3)*sin(w)*exp(-w*w*.06)*(1.-f);}return g;}
      ` + s.fragmentShader
        .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
      float wPud=0.,wDamp=0.;vec2 wSl=vec2(0.);if(uWet>.005){vec3 a=texture2D(tPud,vWx.xz/47.).rgb;float b=texture2D(tPud,vWx.zx/11.).r,f=a.r*.78+b*.22;wPud=smoothstep(1.-uPud*1.06-.03,1.-uPud*1.06+.05,f)*${flat.toFixed(2)};
       wDamp=uWet*(.6+.4*smoothstep(.15,.7,a.g));diffuseColor.rgb*=mix(1.,.5,wDamp)*mix(1.,.62,wPud);roughnessFactor=mix(roughnessFactor,.36,wDamp);
       if(uFall>.01&&length(vWx-cameraPosition)<60.)wSl=rings(vWx.xz)*uFall*(.25+.75*wPud);}`)
        .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
      if(uWet>.005){vec3 up=normalize((viewMatrix*vec4(0.,1.,0.,0.)).xyz);normal=normalize(mix(normal,up,min(.96,wPud+.35*wDamp))+(viewMatrix*vec4(wSl.x,0.,wSl.y,0.)).xyz*.12);}`)
        .replace('#include <opaque_fragment>', `if(uWet>.005){vec3 V=normalize(vWx-cameraPosition);float c=max(-V.y,0.),F=.02+.98*pow(1.-c,5.);vec3 R=mix(uSkyH,uSkyZ,clamp(c*1.4,0.,1.));
       if(uReflOn>.001){vec4 q=uReflM*vec4(vWx,1.);vec2 u=q.xy/q.w+wSl*.018;float sp=mix(.05,.004,wPud);vec3 s=vec3(0.);for(int i=0;i<6;i++){float k=(float(i)-2.5)/2.5;s+=texture2D(tRefl,clamp(u+vec2(k*sp*.12,k*sp),.002,.998)).rgb;}vec2 rim=min(u,1.-u);float valid=smoothstep(0.,.05,min(rim.x,rim.y))*step(.001,q.w);R=mix(R,clamp(s/6.,vec3(0.),vec3(12.)),valid*uReflOn);}
       float k=F*mix(wDamp*.62,1.,wPud)*smoothstep(${(RY - 1).toFixed(2)},${(RY - .2).toFixed(2)},vWx.y);outgoingLight=mix(outgoingLight,R,k);}
      #include <opaque_fragment>`);
    };
    m.customProgramCacheKey = () => 'wet' + flat; m.needsUpdate = true;
  }
  for (const m of E.roadMats) wetRoad(m);
  for (const m of E.pathMats) wetRoad(m, .55);

  /* ---- falling rain, splashes and wheel spray (all moved on the graphics card) ---- */
  const quad = (n, attrs) => { const g = new THREE.InstancedBufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute([-1, 0, 0, 1, 0, 0, 1, 1, 0, -1, 1, 0], 3)); g.setIndex([0, 1, 2, 0, 2, 3]); for (const k in attrs) g.setAttribute(k, attrs[k]); g.instanceCount = 0; return g; };
  let sd = 7; const rnd = () => (sd = (sd * 16807) % 2147483647) / 2147483647;
  const seeds = n => { const a = new Float32Array(n * 4); for (let i = 0; i < a.length; i++) a[i] = rnd(); return new THREE.InstancedBufferAttribute(a, 4); };
  const uf = { uT: { value: 0 }, uWind: { value: new THREE.Vector2(1.1, .5) }, uV: { value: 8 }, uCol: { value: new THREE.Color() }, uPx: { value: new THREE.Vector2(1280, 720) } };
  const mat = (vs, fs, extra = {}) => new THREE.ShaderMaterial({ uniforms: { ...uf, ...extra }, transparent: true, depthWrite: false, side: THREE.DoubleSide, vertexShader: vs, fragmentShader: fs.replace('END', '\n#include <tonemapping_fragment>\n#include <colorspace_fragment>\n') });
  const add = (g, m, o) => { const x = new THREE.Mesh(g, m); x.frustumCulled = false; x.renderOrder = o; x.visible = false; scene.add(x); return x; };
  const fall = add(quad(18000, { s: seeds(18000) }), mat(`attribute vec4 s;uniform float uT,uV;uniform vec2 uWind,uPx;varying float vA;varying vec2 vQ;
   void main(){bool far=s.w>.55;vec3 B=far?vec3(120.,50.,120.):vec3(34.,24.,34.);vec3 v=vec3(uWind.x,-uV*(.85+.3*fract(s.w*37.)),uWind.y);vec3 fw=-vec3(viewMatrix[0][2],viewMatrix[1][2],viewMatrix[2][2]);
    vec3 c=cameraPosition+fw*B*.42-B*.5;vec3 p=mod(s.xyz*B+v*uT-c,B)+c;vec4 a=projectionMatrix*viewMatrix*vec4(p,1.),b=projectionMatrix*viewMatrix*vec4(p-v*(far?.04:.033),1.);vQ=vec2(position.x,position.y);
    if(p.y<${RY.toFixed(2)}||a.w<.6||b.w<.6){gl_Position=vec4(2.,2.,2.,1.);return;}
    vec2 d=(b.xy/b.w-a.xy/a.w)*uPx;d=length(d)>1e-3?normalize(d):vec2(0.,1.);vec2 n=vec2(-d.y,d.x);float w=(far?.018:.0045)*projectionMatrix[1][1]*uPx.y*.5/a.w,wp=clamp(w,.55,5.);vA=(far?.26:.62)*min(1.,w/wp+.2)*smoothstep(.6,3.,a.w)*(far?1.:1.-smoothstep(16.,30.,a.w));
    vec4 q=mix(a,b,position.y);q.xy+=n*position.x*wp/uPx*2.*q.w*.5;gl_Position=q;}`,
    `uniform vec3 uCol;varying float vA;varying vec2 vQ;void main(){float a=vA*(1.-vQ.x*vQ.x)*smoothstep(0.,.25,vQ.y)*(1.-smoothstep(.6,1.,vQ.y));gl_FragColor=vec4(uCol*1.25,clamp(a,0.,.55));END}`), 12);
  fall.material.forceSinglePass=true;
  fall.material.blending=THREE.AdditiveBlending;
  const splash = add(quad(2000, { s: seeds(2000) }), mat(`attribute vec4 s;uniform float uT;varying vec2 vU;varying float vA;float h(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
   void main(){float t=uT/.3+s.w*5.,k=mod(floor(t),977.),u=fract(t);vec3 fw=-vec3(viewMatrix[0][2],0.,viewMatrix[2][2]);fw=normalize(fw+1e-4);vec2 r=vec2(h(s.xy+k*.013),h(s.yz+k*.017))-.5;vec3 rt=vec3(-fw.z,0.,fw.x);
    vec3 p=vec3(cameraPosition.x,${(RY + .02).toFixed(2)},cameraPosition.z)+fw*(22.+r.x*40.)+rt*r.y*44.;vec3 q=p+rt*position.x*.115*(.6+.8*s.x)+vec3(0.,(position.y-.18)*.23*(.6+.8*s.x),0.);
    float f=floor(u*8.),d=distance(p,cameraPosition);vU=vec2((position.x*.5+.5+mod(f,4.))/4.,(position.y+(f<4.?1.:0.))/2.);vA=.6*(1.-smoothstep(16.,40.,d));gl_Position=cameraPosition.y>45.?vec4(2.,2.,2.,1.):projectionMatrix*viewMatrix*vec4(q,1.);}`,
    `uniform sampler2D tM;uniform vec3 uCol;varying vec2 vU;varying float vA;void main(){float a=texture2D(tM,vU).r*vA;if(a<.01)discard;gl_FragColor=vec4(uCol*1.35,a);END}`, { tM: { value: tSpl } }), 11);
  const NP = 480, pA = new THREE.InstancedBufferAttribute(new Float32Array(NP * 4), 4), pB = new THREE.InstancedBufferAttribute(new Float32Array(NP * 2), 2);
  const spray = add(quad(NP, { a: pA, b: pB }), mat(`attribute vec4 a;attribute vec2 b;varying vec2 vU;varying float vA;void main(){float c=cos(b.y*6.28),s=sin(b.y*6.28);vec2 q=vec2(position.x,position.y*2.-1.);q=mat2(c,s,-s,c)*q;vec4 p=viewMatrix*vec4(a.xyz,1.);p.xy+=q*a.w*vec2(1.,.75);float k=floor(b.y*3.99);vU=(vec2(position.x*.5+.5,position.y)+vec2(mod(k,2.),floor(k/2.)))/2.;vA=b.x;gl_Position=projectionMatrix*p;}`,
    `uniform sampler2D tM;uniform vec3 uCol;varying vec2 vU;varying float vA;void main(){gl_FragColor=vec4(uCol*1.12,texture2D(tM,vU).r*vA);END}`, { tM: { value: tSpr } }), 10);
  W.objects = [fall, splash, spray];
  W.setSpray = (list, cam, driver, dims) => {
    let n = 0; const wet = W.cur.wet; if (wet > .2) for (const v of list) {
      const sp = v.v || 0; if (v.parked || sp < 2.2) continue; const d = Math.hypot(v.x - cam.x, v.z - cam.z); if (d > 110 || cam.y > 90) continue;
      const L = v.t.l, w = v.t.w, s = Math.sin(v.yaw), c = Math.cos(v.yaw), str = cl((sp - 2) / 9) * wet * (L < 2.6 ? .4 : L > 6 ? 1.25 : 1);
      for (let j = 0; j < (d < 55 ? 6 : 3) && n < NP-(driver?16:0); j++, n++) {
        const id = ((v.id || 1) * .137 + j * .618) % 1, ph = (W.T * 1.7 + id * 5) % 1, sd = j % 2 ? 1 : -1, bk = L * .42 + ph * (1 + sp * .22), ox = sd * w * .38 * (1 + ph * .5);
        pA.setXYZW(n, v.x - s * bk + c * ox, RY + (v.y || 0) + .18 + ph * .5, v.z - c * bk - s * ox, (.22 + ph * .85) * (L > 6 ? 1.5 : L < 2.6 ? .6 : 1)); pB.setXY(n, str * .5 * (1 - ph) * cl(ph * 8), id);
      }
    }
    if(driver&&wet>.2&&Math.abs(driver.v)>2&&driver.sink<.1){
      const si=Math.sin(driver.yaw),co=Math.cos(driver.yaw),speed=Math.abs(driver.v);
      const [track,front,rear]=dims.wb;
      for(let k=0;k<16&&n<NP;k++,n++){
        const phase=(W.T*2.5+(k>>1)*.125)%1,side=k%2?1:-1;
        const z=(driver.v>0?rear:front)-Math.sign(driver.v)*phase*(.48+.13*speed);
        const x=side*(track+.28*phase),strength=wet*cl((speed-2)/12);
        pA.setXYZW(n,driver.x+si*z+co*x,RY+(driver._dipY||0)+.12+phase*.38,driver.z+co*z-si*x,.16+.56*phase);
        pB.setXY(n,strength*.5*(1.-phase)*cl(phase*12),k*.13)
      }
    }
    spray.geometry.instanceCount = n; spray.visible = n > 0; pA.needsUpdate = pB.needsUpdate = true;
  };

  /* off-screen pictures are drawn with the same shader programs as the screen (tone mapped, sRGB), so switching rain on compiles almost nothing */
  const asScreen = rt => { rt.isXRRenderTarget = true; rt.texture.colorSpace = THREE.SRGBColorSpace; return rt; };
  // three.js mixes haze in after the colour conversion, and off-screen it would use the unconverted (darker) haze colour
  const drawOff = cam => { const f = scene.fog.color, r = f.r, g = f.g, b = f.b; f.convertLinearToSRGB(); renderer.render(scene, cam); f.r = r; f.g = g; f.b = b; };
  /* ---- mirror image for the wet road ---- */
  const mir = new Map(), mCam = new THREE.PerspectiveCamera(), bias = new THREE.Matrix4().set(.5, 0, 0, .5, 0, .5, 0, .5, 0, 0, .5, .5, 0, 0, 0, 1);
  const PY = RY + .03, pl = new THREE.Plane(), cp = new THREE.Vector4(), qv = new THREE.Vector4(), f3 = new THREE.Vector3(), sz = new THREE.Vector2();
  function mirror(cam, w, h, key) {
    let M = mir.get(key); if (!M) { if (mir.size > 7) { const k0 = mir.keys().next().value; mir.get(k0).rt.dispose(); mir.delete(k0); } mir.set(key, M = { rt: new THREE.WebGLRenderTarget(16, 16, { type: THREE.HalfFloatType }), m: new THREE.Matrix4(), pos: new THREE.Vector3(1e9), n: key }); }
    const mRT = M.rt; if (key && M.pos.equals(cam.position) && (W.holdMirror || (W.shareMirror && ++M.n % 3))) { U.uReflM.value.copy(M.m); U.tRefl.value = mRT.texture; U.uReflOn.value = cl((W.cur.wet-.24)/.16); return; } M.pos.copy(cam.position);
    const ratio=key?.5:W.mirrorScale*W.renderScale;const rw=Math.max(16,Math.round(w*ratio)),rh=Math.max(16,Math.round(h*ratio)); if (mRT.width !== rw || mRT.height !== rh) mRT.setSize(rw, rh);
    cam.updateMatrixWorld(); const p = cam.position; cam.getWorldDirection(f3); mCam.position.set(p.x, 2 * PY - p.y, p.z); 
    // mirrored camera basis: right stays, up and forward flip their height
    const u = new THREE.Vector3(0, 1, 0).applyQuaternion(cam.quaternion); mCam.up.set(-u.x, u.y, -u.z); mCam.lookAt(p.x + f3.x, 2 * PY - p.y - f3.y, p.z + f3.z); mCam.near = cam.near; mCam.far = Math.min(cam.far, 1500); mCam.projectionMatrix.copy(cam.projectionMatrix); mCam.updateMatrixWorld();
    U.uReflM.value.copy(bias).multiply(mCam.projectionMatrix).multiply(mCam.matrixWorldInverse);
    pl.set(new THREE.Vector3(0, 1, 0), -(PY + .02)).applyMatrix4(mCam.matrixWorldInverse); cp.set(pl.normal.x, pl.normal.y, pl.normal.z, pl.constant); const e = mCam.projectionMatrix.elements;
    qv.set((Math.sign(cp.x) + e[8]) / e[0], (Math.sign(cp.y) + e[9]) / e[5], -1, (1 + e[10]) / e[14]); cp.multiplyScalar(2 / cp.dot(qv)); e[2] = cp.x; e[6] = cp.y; e[10] = cp.z + 1; e[14] = cp.w; mCam.projectionMatrixInverse.copy(mCam.projectionMatrix).invert();
    const vis = W.objects.map(o => o.visible), au = renderer.shadowMap.autoUpdate, sc = renderer.getScissorTest(), hid = E.hideInMirror().filter(o => o.visible); W.objects.forEach(o => o.visible = false); hid.forEach(o => o.visible = false);
    U.tRefl.value = blank; U.uReflOn.value = 0; renderer.shadowMap.autoUpdate = false; renderer.setScissorTest(false); const rt = renderer.getRenderTarget(); try {renderer.setRenderTarget(mRT); renderer.clear(); (W.mirrorDraw||((c,fn)=>fn()))(mCam,()=>renderer.render(scene,mCam));} finally {renderer.setRenderTarget(rt);
    renderer.setScissorTest(sc); renderer.shadowMap.autoUpdate = au; W.objects.forEach((o, i) => o.visible = vis[i]); hid.forEach(o => o.visible = true); } M.m.copy(U.uReflM.value); U.tRefl.value = mRT.texture; U.uReflOn.value = cl((W.cur.wet-.24)/.16);
  }

  /* ---- camera glass ---- */
  const shotRT = asScreen(new THREE.WebGLRenderTarget(16, 16, { type: THREE.HalfFloatType, samples: 4 }));
  const mkLens = () => new THREE.WebGLRenderTarget(16, 16, { type: THREE.HalfFloatType, depthBuffer: false, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter });
  const LU = { tS: { value: null }, tD: { value: tDrop }, tI: { value: tId }, tG: { value: tDirt }, uR: { value: new THREE.Vector2() }, uT: { value: 0 }, uS: { value: new THREE.Vector4() }, uDrops: { value: 0 }, uRun: { value: 0 }, uFlow: { value: 0 }, uFog: { value: 0 }, uBlur: { value: 0 }, uDirt: { value: 0 }, uNight: { value: 0 }, uWetSky: { value: 0 } };
  const lm = new THREE.ShaderMaterial({ uniforms: LU, depthTest: false, depthWrite: false, vertexShader: 'varying vec2 vU;void main(){vU=uv;gl_Position=vec4(position.xy,0.,1.);}', fragmentShader: `
   uniform sampler2D tS,tD,tI,tG;uniform vec2 uR;uniform vec4 uS;uniform float uT,uDrops,uRun,uFlow,uFog,uBlur,uDirt,uNight,uWetSky;varying vec2 vU;
   float h1(float n){return fract(sin(n*91.345)*47453.5453);}float h2(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
   float gr(vec2 p){vec3 q=fract(vec3(p.xyx)*.1031);q+=dot(q,q.yzx+33.33);return fract((q.x+q.y)*q.z);}
   float ns(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(h2(i),h2(i+vec2(1,0)),f.x),mix(h2(i+vec2(0,1)),h2(i+vec2(1,1)),f.x),f.y);}
   vec3 tap(vec2 u,float l){return min(textureLod(tS,clamp(u,.001,.999),l).rgb,vec3(12.));}
   vec3 B(vec2 u,float l){if(l<.08)return tap(u,0.);vec2 r=exp2(l)*.85/uR;float m=max(l-1.,0.);vec3 c=tap(u,m)*2.;for(int i=0;i<8;i++){float a=float(i)*.7854+.3;c+=tap(u+vec2(cos(a),sin(a))*r*(i%2==0?1.:.55),m);}return c/10.;}
   void run(vec2 u,float cols,float sd,inout vec2 n,inout float m,inout float wipe){float a=uR.x/uR.y;vec2 g=vec2(u.x*cols*a,u.y);float id=floor(g.x),r=h1(id+sd);if(r>uRun*.75)return;float t=uT*(.05+.11*h1(id*3.1+sd))+r*9.,c=floor(t),f=fract(t);f=f*.75+.25*(f+.12*sin(f*25.+id));
    float hy=1.15-1.4*f,x=.5+.28*(h1(id+c*7.+sd)-.5)+.13*sin(u.y*17.+id*4.)+.05*sin(u.y*47.+id);float dx=(g.x-id-x);vec2 d=vec2(dx,(u.y-hy)*cols*.75);d.y*=d.y>0.?.45:1.;float k=smoothstep(.17,.05,length(d));
    float tr=smoothstep(.085,.02,abs(dx))*step(hy,u.y)*smoothstep(hy+.75,hy,u.y);n+=vec2(d.x,d.y)*k*5.+vec2(dx*7.,.15*sin(u.y*90.+id))*tr;m=max(m,max(k,tr*.75));wipe=max(wipe,max(k,smoothstep(.14,.05,abs(dx))*step(hy,u.y)*smoothstep(hy+.9,hy+.1,u.y)));}
   void main(){vec2 u=vU;float asp=uR.x/uR.y;vec3 g=texture2D(tG,vec2(uS.x>0.?u.x:1.-u.x,u.y)).rgb;
    // sheet of water sliding down the glass
    vec2 w=vec2(ns(vec2(u.x*15.*asp+uS.z,u.y*1.6+uT*.8)),ns(vec2(u.x*11.*asp-uS.w,u.y*1.3+uT*1.1)))-.5;w+=.5*(vec2(ns(vec2(u.x*43.*asp,u.y*2.6+uT*1.7)),ns(vec2(u.x*37.*asp+9.,u.y*2.3+uT*1.5)))-.5);vec2 uu=u+w*vec2(.013,.022)*uFlow;
    vec2 rn=vec2(0.);float rm=0.,wipe=0.;if(uRun>.01){run(u,7.,uS.z,rn,rm,wipe);run(u+.37,12.,uS.w+5.,rn,rm,wipe);}
    // beads of water from the Blender model
    vec2 dn=vec2(0.);float dm=0.;for(int k=0;k<2;k++){vec2 sg=k==0?uS.xy:uS.yx*vec2(-1.,1.);float sc=k==0?1.25+.3*h1(uS.z):2.1;vec2 q=u*sc+vec2(h1(uS.w+float(k)),h1(uS.z+3.+float(k)));q=mix(1.-q,q,step(0.,sg));float id=texture2D(tI,q).r;if(id>.02){float per=14.+30.*h1(id*17.),t=uT/per+h1(id*5.+uS.z),c=floor(t),f=t-c;vec3 d=textureLod(tD,q,1.9).rgb;
      float on=step(h1(id*31.+c*1.7+uS.w+float(k)*9.),uDrops*(k==0?1.:.7))*smoothstep(0.,.04,f)*(1.-smoothstep(.93,1.,f));float mk=smoothstep(.03,.34,d.b)*on;dn=mix(dn,(d.rg*2.-1.)*sg,mk);dm=max(dm,mk);}}
    dm*=1.-wipe*.85*step(.01,rm+wipe);
    float fg=uFog*(.62+.55*ns(u*vec2(3.,2.2)+uS.zw+uT*.03)+.15*g.g)*(1.-.75*wipe)*(1.-.6*dm);fg=clamp(fg,0.,1.);float l=max(uBlur,max(fg*4.6,uFlow*1.5));l+=uDirt*g.r*1.4;
    vec3 c=B(uu,l);if(uFlow>.02){vec2 v=vec2(0.,.010*uFlow*(.55+.9*gr(gl_FragCoord.xy)));c=(c*2.+B(uu+v,l)+B(uu-v,l)+B(uu+2.*v,l+.4)+B(uu-2.*v,l+.4))/6.;}vec3 av=tap(vec2(.5),9.);
    if(rm>.01)c=mix(c,B(uu-rn*.055,1.3+uBlur)*(1.-.22*min(1.,length(rn))),min(1.,rm*1.1));
    if(dm>.01){float e=length(dn);vec3 d=B(clamp(u-dn*vec2(.17,.26),.01,.99),3.1+uBlur*.6);d*=1.04-.34*smoothstep(.5,1.,e);c=mix(c,d,dm*.9);}
    // fogged glass scatters light; dirt darkens and catches glare
    c=mix(c,mix(B(u,6.),av,.5)*1.04+.008,fg*.62);vec3 gl=tap(u,4.)+tap(u,5.4)+tap(u,6.8);c+=gl*(.012+.075*uNight)*(.25+uFog+uFlow*.7+uDrops*.6+uDirt*(.5+1.5*g.r));
    c*=1.-uDirt*(.30*g.r+.10*g.g);c=mix(c,av*1.05,uDirt*g.g*.22);
    float y=dot(c,vec3(.2126,.7152,.0722));c=mix(c,vec3(y),.18*uWetSky);c=max(c,0.);gl_FragColor=vec4(pow(min(1.02*c/(1.+c),1.),vec3(1./2.2)),1.);
    float nz=gr(gl_FragCoord.xy+floor(fract(uT*7.13)*900.)*vec2(3.,7.))-.5;gl_FragColor.rgb+=nz*(.022+.05*uNight+.012*uWetSky);
   }` });
  const lScene = new THREE.Scene(), lCam = new THREE.Camera(), lq = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), lm); lq.frustumCulled = false; lScene.add(lq);
  const dm = new THREE.ShaderMaterial({ uniforms: { t: { value: shotRT.texture } }, depthTest: false, depthWrite: false, vertexShader: lm.vertexShader, fragmentShader: 'uniform sampler2D t;varying vec2 vU;void main(){vec3 c=pow(clamp(texture2D(t,vU).rgb,0.,1.),vec3(2.2));gl_FragColor=vec4(c/(1.02-c),1.);}' });
  const hash = n => { const x = Math.sin(n * 91.345 + 3.1) * 47453.5453; return x - Math.floor(x); };
  function lensNow(seed) { // what is on this camera's glass right now
    const k = W.strength, r = W.level === 6 ? 0 : W.level, slow = f => .5 + .5 * Math.sin(W.T * f + seed * 12.9) * Math.cos(W.T * f * .61 + seed * 4.1);
    const P = { clear: {}, drops: { drops: .85 }, water: { drops: .45, run: 1, flow: 1 }, fog: { drops: .22, fog: .95 }, focus: { blur: 3 }, dirty: { dirt: 1 },
      auto: r > 3 ? { drops: .16 + .14 * (r - 4), fog: (.16 + .16 * (r - 4)) * (.6 + .6 * slow(.05)), blur: .35, dirt: .15 } : r ? { drops: [0, .32, .6, .8][r] * (.6 + .6 * slow(.05)), run: [0, 0, .55, 1][r], flow: [0, 0, .16, .62][r] * (.4 + .9 * slow(.11)), fog: [0, .1, .24, .36][r] * 1.5 * Math.max(0, slow(.037) - .25), blur: [0, .15, .45, .8][r] * (.5 + slow(.07)), dirt: .2 + .25 * hash(seed) } : { dirt: .12 } }[W.lens] || {};
    const o = {}; for (const n of ['drops', 'run', 'flow', 'fog', 'blur', 'dirt']) o[n] = (P[n] || 0) * k; return o;
  }
  W.lensState = seed => W.lensOverride || lensNow(seed);
  W.camFog = cam => { const y = cam.position.y, f = W.cur.fog / (1 + Math.max(0, y - 25) / 55); scene.fog.density = W.fogBase + Math.min(f,.42/Math.max(1,y-25)); }; // from high above, haze never hides the campus
  // A cube capture must never sample the road mirror from the previous camera.
  W.plain = draw => {
    const enabled = U.uReflOn.value, texture = U.tRefl.value;
    U.uReflOn.value = 0;
    U.tRefl.value = blank;
    try { return draw(); }
    finally { U.uReflOn.value = enabled; U.tRefl.value = texture; }
  };
  W.shareMirror = true;
  W.prepare = (cam, w, h, key = 0) => { W.camFog(cam); uf.uPx.value.set(w, h); if (W.cur.wet > .24 && W.reflect && cam.position.y < 160) mirror(cam, w, h, key); else { U.uReflOn.value = 0; U.tRefl.value = blank; } };
  /* draws one camera picture into the given part of the screen (viewport as three.js takes it) */
  W.view = (cam, x, y, w, h, seed = 1, turn = 0) => { const ex = renderer.toneMappingExposure; renderer.toneMappingExposure = ex * (1 + W.night * .9); try { view(cam, x, y, w, h, seed, turn); } finally { renderer.toneMappingExposure = ex; } };
  const kept = new Map(); // last picture of each camera; turn: 0 draw now, 1 draw now and keep, 2 show the kept picture again
  const view = (cam, x, y, w, h, seed, turn) => {
    const pr = renderer.getPixelRatio(), rw = Math.max(2, Math.round(w * pr)), rh = Math.max(2, Math.round(h * pr)), L = W.lensState(seed), on = L.drops + L.run + L.flow + L.fog + L.blur + L.dirt > .01, key = turn ? seed : 0;
    let K = kept.get(key); if (!K) { if (kept.size > 6) { const k0 = kept.keys().next().value; kept.get(k0).rt.dispose(); kept.delete(k0); } kept.set(key, K = { rt: mkLens(), pos: new THREE.Vector3(1e9) }); } const lens = K.rt, again = turn === 2 && lens.width === rw && lens.height === rh && K.pos.equals(cam.position);
    if (!again) W.prepare(cam, rw, rh, seed);
    renderer.setViewport(x, y, w, h); renderer.setScissor(x, y, w, h); if (!on && !turn) { renderer.render(scene, cam); return; }
    if (!again) {
      if (lens.width !== rw || lens.height !== rh) lens.setSize(rw, rh); if (shotRT.width !== rw || shotRT.height !== rh) shotRT.setSize(rw, rh); K.pos.copy(cam.position);
      const sc = renderer.getScissorTest(); renderer.setScissorTest(false); renderer.setRenderTarget(shotRT); renderer.clear(); drawOff(cam); lq.material = dm; renderer.setRenderTarget(lens); renderer.render(lScene, lCam); lq.material = lm; renderer.setRenderTarget(null); renderer.setScissorTest(sc); renderer.setViewport(x, y, w, h); renderer.setScissor(x, y, w, h);
    }
    LU.tS.value = lens.texture;
    LU.uR.value.set(rw, rh); LU.uT.value = W.T % 5000; LU.uS.value.set(hash(seed) > .5 ? 1 : -1, hash(seed + 9) > .5 ? 1 : -1, hash(seed + 2) * 50, hash(seed + 5) * 50); LU.uDrops.value = L.drops; LU.uRun.value = L.run; LU.uFlow.value = L.flow; LU.uFog.value = L.fog; LU.uBlur.value = L.blur; LU.uDirt.value = L.dirt; LU.uNight.value = W.night; LU.uWetSky.value = W.cur.sky;
    renderer.render(lScene, lCam);
  };
  function apply() {
    const c = W.cur; U.uWet.value = c.wet; U.uPud.value = c.pud; U.uFall.value = cl(c.n / 9000 + .26*cl(c.n/1100)); uf.uV.value = lerp(6, 9, cl(c.n / 18000));
    fall.geometry.instanceCount = Math.round(c.n * W.detail); splash.geometry.instanceCount = Math.round(c.spl * W.detail); fall.visible = c.n > 20; splash.visible = c.spl > 5; if (c.wet < .2) spray.visible = false;
  }
  W.detail = 1; W.updateDetail=apply; W.mirrorScale=.44; W.renderScale=1;
  /* colours follow the sky; called from setTime */
  W.light = (zen, hor, night, dusk) => { W.night = night; U.uSkyZ.value.copy(zen); U.uSkyH.value.copy(hor); uf.uCol.value.copy(hor).multiplyScalar(1 - night * .2).addScalar(.03 + night * .05); };
  W.set = (o, now) => { if (o.level !== undefined) W.level = cl(Math.round(o.level), 0, LV.length - 1); if (o.lens) W.lens = o.lens; if (o.strength !== undefined) W.strength = cl(+o.strength); if (now) { W.cur = { ...LV[W.level] }; apply(); } };
  /* rain builds up over a few seconds; the road dries more slowly than the rain stops. Returns true while the light changes. */
  W.step = dt => {
    W.T += dt; uf.uT.value = W.T % 5000; U.uWT.value = W.T % 1000; const t = LV[W.level], c = W.cur; let ch = false;
    for (const k in t) { const k1 = 1 - Math.exp(-dt / ((k === 'wet' || k === 'pud') ? (t[k]<c[k]? (k==='pud'?14:9) : (k==='pud'?4:2)) : 1.65)), d = t[k] - c[k]; if (d) { if (Math.abs(d) < Math.max(1e-6, .004 * Math.max(Math.abs(t[k]), k === 'n' ? 2000 : k === 'fog' ? .002 : .2))) c[k] = t[k]; else c[k] += d * k1; ch = true; } }
    if (ch) apply(); return ch;
  };
  apply(); return W;
};
