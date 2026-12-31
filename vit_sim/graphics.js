// Urban Flow - Adaptive Traffic Signal System
// Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
//
// Original Author & Sole Intellectual Property Owner: Urban Flow
// Any additions, modifications, or contributed files to this project automatically
// and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

/* Graphics layer of the VIT simulation. Works offline, needs only the bundled three.js.
 *   materials : one place for the shader noise of roads, walls, ground, leaves, car paint and glass (GFX.hook)
 *   picture   : HDR image -> ambient shading (GTAO) -> bloom -> ONE tone mapping + sRGB step (GFX.render)
 *   reflection: a small picture of the surroundings, taken now and then, that cars reflect (GFX.probe)
 *   profiles  : low (direct drawing, cheapest), medium, high, ultra. Post-processed profiles lower the drawing size by themselves when the computer is too slow.
 * The junction-camera pictures used for counting are drawn by weather.js and do not pass through the picture steps here. */
window.__makeGraphics = function (E) {
  const { THREE, renderer, scene, sun, pmrem, WX, RY } = E;
  const cl = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
  const PROFILES = {
    low: { lv: 0, post: false, probe: 0, shadow: 1024, far: 220 },
    high: { lv: 1, post: true, msaa: 2, slices: 2, steps: 3, bloom: 4, probe: 128, every: 3, shadow: 2048, far: 220 },
    medium: { lv: 1, post: true, msaa: 0, slices: 2, steps: 2, bloom: 3, probe: 128, every: 5, shadow: 1536, far: 165 },
    ultra: { lv: 2, post: true, msaa: 4, slices: 3, steps: 5, bloom: 5, probe: 256, every: 1, shadow: 4096, far: 320 } };
  const G = { name: 'high', P: PROFILES.high, scale: 1, auto: true, ao: .9, bloom: .055, envTex: null, stats: {} };

  /* ---------- shadows fade out at the edge of the shadow area instead of ending in a line ---------- */
  const SC = THREE.ShaderChunk, sp = SC.shadowmap_pars_fragment, at = sp.indexOf('return shadow;');
  if (at > 0 && !sp.includes('gfxEdge')) SC.shadowmap_pars_fragment = sp.slice(0, at) + 'vec2 gfxEdge=abs(shadowCoord.xy-.5)*2.;return mix(shadow,1.,smoothstep(.82,.99,max(gfxEdge.x,gfxEdge.y)));' + sp.slice(at + 14);

  /* ================= material system ================= */
  const U = { uGWet: { value: 0 }, uGRain: { value: 0 }, uGT: { value: 0 } };
  // Tileable packed tangent slopes, roughness and cavities. Separate seed from traffic.
  function grainAtlas(){
    const n=256,p=new Uint8Array(n*n*4),z=new Float32Array(n*n);
    let seed=98113;
    for(let i=0;i<z.length;i++){
      seed=(Math.imul(seed,1664525)+1013904223)>>>0;
      z[i]=seed/4294967296;
    }
    const at=(x,y)=>z[(x&255)+((y&255)<<8)];
    for(let y=0;y<n;y++)for(let x=0;x<n;x++){
      const i=4*(x+n*y),h=at(x,y);
      p[i]=128+108*(at(x-1,y)-at(x+1,y));
      p[i+1]=128+108*(at(x,y-1)-at(x,y+1));
      p[i+2]=Math.round(255*(.18+.64*h+.18*at(x+2,y+3)));
      p[i+3]=Math.round(255*(1-.36*Math.max(0,1-3*h)));
    }
    const t=new THREE.DataTexture(p,n,n);t.wrapS=t.wrapT=THREE.RepeatWrapping;
    t.minFilter=THREE.LinearMipmapLinearFilter;t.magFilter=THREE.LinearFilter;t.generateMipmaps=true;t.needsUpdate=true;return t
  }
  // Bake once at startup. Blur is in map space, so it cannot crawl when the camera moves.
  function contactAtlas(){
    const c=document.createElement('canvas');c.width=2048;c.height=1536;
    const ctx=c.getContext('2d');ctx.fillStyle='#fff';ctx.fillRect(0,0,2048,1536);
    ctx.translate(1024,768);ctx.fillStyle='#737373';ctx.strokeStyle='#aeaeae';ctx.lineWidth=2;
    ctx.lineJoin='round';
    for(const {P} of E.buildings||[]){
      ctx.beginPath();for(const [x,z] of P)ctx.lineTo(x,z);ctx.closePath();ctx.stroke();ctx.fill()
    }
    ctx.fillStyle='#b6b6b6';
    for(const list of [E.trees,E.palms])for(const a of list||[]){
      ctx.beginPath();ctx.arc(a.x,a.z,Math.min(2.2,(a.sx||a.r)*.42),0,Math.PI*2);ctx.fill()
    }
    const t=new THREE.CanvasTexture(c);t.flipY=false;return t
  }
  U.uSurface={value:grainAtlas()};U.uContact={value:contactAtlas()};
  const porous=new Set(['road','ground','paving','wall']);
  function surfaceLayer(K,kind){
    if(!porous.has(kind))return;
    if(kind!=='wall')K.c+='\n diffuseColor.rgb*=mix(1.,texture2D(uContact,vGw.xz/vec2(2048.,1536.)+.5).r,.54*(1.-smoothstep(.45,2.8,vGw.y)));';
    if(!G.P.lv)return;
    const road=kind==='road',wall=kind==='wall';
    K.c+='\n vec4 pores=texture2D(uSurface,gp*'+(road?'0.53':wall?'0.22':'0.31')+');diffuseColor.rgb*=1.+(pores.a-.976)*gNear*.6;';
    K.r+='\n roughnessFactor=clamp(roughnessFactor+(pores.b-.5)*gNear*.16*(1.-uGWet),.045,1.);';
    K.n='vec2 slope=(pores.rg-.5)*gNear*(1.-.82*uGWet)*'+(road?'.27':'.15')+';vec3 bumpW='+
      (wall?'vec3(gn.z*slope.x,slope.y,-gn.x*slope.x)':'vec3(slope.x,0.,slope.y)')+
      ';normal=normalize(normal+mat3(viewMatrix)*bumpW);';
  }
  const NOISE = `
  float gH(vec2 p){vec3 q=fract(vec3(p.xyx)*.1031);q+=dot(q,q.yzx+33.33);return fract((q.x+q.y)*q.z);}
  vec2 gH2(vec2 p){vec3 q=fract(vec3(p.xyx)*vec3(.1031,.1030,.0973));q+=dot(q,q.yzx+33.33);return fract((q.xx+q.yz)*q.zy);}
  float gN(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*f*(f*(f*6.-15.)+10.);return mix(mix(gH(i),gH(i+vec2(1,0)),f.x),mix(gH(i+vec2(0,1)),gH(i+vec2(1,1)),f.x),f.y);}
  #if GL>0
  float gF(vec2 p){float v=0.,a=.5;for(int i=0;i<GL+2;i++){v+=a*gN(p);p=mat2(1.6,1.2,-1.2,1.6)*p+vec2(3.7,9.1);a*=.5;}return v/(1.-a*2.);}   // layered noise (FBM)
  float gW(vec2 p){vec2 q=vec2(gN(p+1.7),gN(p*1.3+9.2));return gF(p+1.9*q);}                                                              // domain warp
  #else
  float gF(vec2 p){return .65*gN(p)+.35*gN(p*2.3+5.);}
  float gW(vec2 p){return gF(p);}
  #endif
  `;
  const FINE = 'float gd=length(vViewPosition);float gNear=(1.-smoothstep(7.,38.,gd)),gMid=(1.-smoothstep(60.,260.,gd));';
  const grain = (p, a, b) => `(gNear>0.?mix(.5,gN(${p}*${a})*.6+gN(${p}*${b})*.4,gNear):.5)`;
  // every entry: c = colour code (diffuseColor, vGw world place, vGl place on the object, vGn world normal), r = roughness code, n = normal code, l = light code
  const KIND = {
    road: o => ({ c: `${FINE}vec2 gp=vGw.xz;float gm=gW(gp*.045),gk=gF(gp*.33+7.),gf=${grain('gp', '19.', '43.')};
      float gTrack=0.;${o.lanes ? `{float l=abs(fract(vMapUv.x*${o.lanes.toFixed(1)})-.5);gTrack=exp(-pow(abs(l-.2)*13.,2.))*(.5+.5*gk)*gMid;
       float shoulder=smoothstep(.417,.497,abs(vMapUv.x-.5)+.025*(gf-.5))*(.28+.72*gk)*gMid;
       diffuseColor.rgb=mix(diffuseColor.rgb,vec3(.16,.124,.086),shoulder*.29*(1.-uGWet*.76));}` : ''}
      diffuseColor.rgb*=1.+(gm-.5)*.36+(gk-.5)*.2+(gf-.5)*.3-gTrack*.13;diffuseColor.rgb=mix(diffuseColor.rgb,diffuseColor.rgb*vec3(1.1,1.02,.9),smoothstep(.52,.74,gm)*.7);`,
      r: `roughnessFactor=clamp(roughnessFactor+.12+(gk-.5)*.26+(gf-.5)*.3-gTrack*.12,.05,1.);` }),
    paving: () => ({ c: `${FINE}vec2 gp=vGw.xz;float gm=gW(gp*.09),gk=gF(gp*.7+3.),gf=${grain('gp', '17.', '37.')};diffuseColor.rgb*=.95+(gm-.5)*.42+(gk-.5)*.24+(gf-.5)*.22;
      diffuseColor.rgb=mix(diffuseColor.rgb,vec3(dot(diffuseColor.rgb,vec3(.33)))*vec3(1.02,.98,.88),.1+.3*smoothstep(.5,.75,gm));`, r: `roughnessFactor=clamp(roughnessFactor+(gk-.5)*.25,.1,1.);` }),
    wall: o => ({ c: `${FINE}vec3 gn=normalize(vGn);float gv=1.-smoothstep(.35,.75,abs(gn.y));vec2 gp=mix(vGw.xz,vec2(vGw.x*gn.z-vGw.z*gn.x,vGw.y),step(.5,gv));
      float gm=gW(gp*.11),gk=gF(gp*.8+4.),gf=${grain('gp', '14.', '33.')},gs=gF(vec2(gp.x*1.6,gp.y*.09))*gv;
      diffuseColor.rgb*=${(o.dim || 1).toFixed(3)}*(1.+(gm-.5)*.2+(gk-.5)*.1+(gf-.5)*.12);
      diffuseColor.rgb*=mix(vec3(1.),vec3(.80,.76,.69),smoothstep(.55,.82,gs)*${(o.streak ?? .5).toFixed(2)});
      float gb=gv*(1.-smoothstep(0.,2.4,vGw.y-${RY.toFixed(2)}))*(.35+.65*gk);diffuseColor.rgb*=mix(vec3(1.),vec3(.66,.60,.52),gb*${(o.base ?? .6).toFixed(2)});
      diffuseColor.rgb*=1.-uGWet*(.12+.16*gs+.16*(1.-gv));`,
      r: `roughnessFactor=clamp(roughnessFactor+(gk-.5)*.18-uGWet*.22*(1.-.5*gv),.05,1.);` }),
    ground: () => ({ c: `${FINE}vec2 gp=vGw.xz;float gm=gW(gp*.017),gk=gF(gp*.16+3.),gf=${grain('gp', '5.3', '17.')},gl=dot(diffuseColor.rgb,vec3(.3,.6,.1));
      vec3 gLush=mix(vec3(gl),diffuseColor.rgb,.86)*vec3(.74,1.,.70),gDry=diffuseColor.rgb*vec3(1.1,1.02,.86),gSoil=vec3(1.24,.98,.70)*gl*.95;
      diffuseColor.rgb=mix(gLush,gDry,smoothstep(.36,.68,gm*.75+gk*.25));diffuseColor.rgb=mix(diffuseColor.rgb,gSoil,smoothstep(.60,.76,gk*.6+gm*.4)*.75);
      diffuseColor.rgb*=.92+(gk-.5)*.44*gMid+(gf-.5)*.5;`, r: `roughnessFactor=1.-uGWet*(.1+.35*smoothstep(.5,.7,gk));` }),
    leaf: o => ({ c: `float gk=gN(vGw.xz*.21+vGw.y*.3),gm=gN(vGw.xz*.023);diffuseColor.rgb=mix(vec3(dot(diffuseColor.rgb,vec3(.3,.6,.1))),diffuseColor.rgb,.84)*(.84+.36*gk)*mix(vec3(1.),vec3(1.12,1.03,.82),smoothstep(.45,.8,gm));`,
      r: `roughnessFactor=clamp(roughnessFactor-.12+(gk-.5)*.2-uGWet*.25,.2,1.);`,
      // light that passes through thin leaves: strongest when the sun stands behind the leaf (an approximation, leaves only)
      l: `
      #if NUM_DIR_LIGHTS>0
      {vec3 gL=directionalLights[0].direction,gV=normalize(vViewPosition);float gB=pow(clamp(dot(gV,-normalize(gL+normal*.4)),0.,1.),3.)*.78+clamp(-dot(normal,gL),0.,1.)*.46;
       gB*=mix(.52,1.14,gk)*(1.-.21*uGWet);
       reflectedLight.directDiffuse+=directLight.color*diffuseColor.rgb*vec3(1.05,1.2,.42)*gB*RECIPROCAL_PI*${(o.sss || 1).toFixed(2)};}
      #endif` }),
    paint: () => ({ c: `float gd=length(vViewPosition);float gNear=1.-smoothstep(4.,16.,gd),gMid=1.-smoothstep(15.,60.,gd);vec2 gp=vec2(vGl.z+vGl.x*.7,vGl.y);float gk=gF(gp*2.3+vec2(vGl.x,0.));
      vec4 flake=texture2D(uSurface,vec2(vGl.z+vGl.x*.9,vGl.y+.58*vGl.x)*1.33);
      float sparkle=smoothstep(.70,.87,flake.b)*gNear*metalness;
      diffuseColor.rgb+=sparkle*vec3(.044,.046,.05);
      float gDust=(1.-smoothstep(.2,.85,vGl.y))*(.3+.7*gk)*(1.-uGWet)*gMid;diffuseColor.rgb*=1.+(gk-.5)*.06;diffuseColor.rgb=mix(diffuseColor.rgb,vec3(.30,.26,.21),gDust*.16);`,
      r: `roughnessFactor=clamp(roughnessFactor+(gk-.5)*.05+gDust*.23+(flake.b-.5)*.08*gNear-.064*uGWet,.04,1.);`,
      // metallic flakes tilt only the colour layer; the clear lacquer above stays smooth, and carries water beads in rain
      n: `if(gNear>0.){vec2 gc=vec2(vGl.z+vGl.y*.37,vGl.x+vGl.y*.61)*260.;vec2 gw=fwidth(gc);vec2 gh=gH2(floor(gc))-.5;normal=normalize(normal+vec3(gh,0.)*.046*gNear*(1.-smoothstep(.25,.9,max(gw.x,gw.y))));}`,
      cc: `if(uGRain>.01&&gNear>0.){vec2 gb=bead(vec2(vGl.z,vGl.x+vGl.y),24.)+bead(vec2(vGl.z,vGl.x+vGl.y)+7.3,41.);clearcoatNormal=normalize(clearcoatNormal+vec3(gb,0.)*.55*uGRain*gNear);}` }),
    rubber: () => ({c:'float tread=gN(vGl.zy*62.+vGl.x);diffuseColor.rgb*=.89+.17*tread-.14*uGWet;',r:'roughnessFactor=clamp(.79+.13*tread-.31*uGWet,.38,.96);'}),
    alloy: () => ({c:'float polish=gN(vGl.xy*41.+vGl.z*19.);',r:'roughnessFactor=clamp(roughnessFactor+.08*(polish-.5)-.025*uGWet,.11,.72);'}),
    glass: () => ({ c: 'float gd=length(vViewPosition);float gNear=1.-smoothstep(5.,18.,gd);float edge=pow(1.-clamp(abs(dot(normalize(vViewPosition),normalize(vNormal))),0.,1.),4.);diffuseColor.rgb=mix(diffuseColor.rgb,vec3(.24,.34,.43),edge*.24);', r: '',
      n: `if(uGRain>.01&&gNear>0.){vec2 gq=vec2(vGl.x+vGl.z*.8,vGl.y);vec2 gb=bead(gq,20.)+bead(gq+vec2(0.,uGT*.16*(.5+gH(vec2(floor(gq.x*30.),3.)))),30.);normal=normalize(normal+vec3(gb,0.)*.5*uGRain*gNear);}` }) };
  const BEAD = 'vec2 bead(vec2 p,float s){p*=s;vec2 i=floor(p),h=gH2(i);vec2 d=fract(p)-.25-.5*h;float r=.12+.2*gH(i+5.);float q=length(d)/r;return q<1.&&h.x>.35?d/r*q*1.6:vec2(0.);}\n';
  const hooked = [];
  G.hook = (m, kind, o = {}) => {
    if (!m || m.userData.gfx || !m.isMeshStandardMaterial) return m;
    const before = m.onBeforeCompile, own = before !== THREE.Material.prototype.onBeforeCompile, oldKey = own ? m.customProgramCacheKey() : '', tag = kind + JSON.stringify(o);
    m.userData.gfx = kind; hooked.push(m);
    m.onBeforeCompile = (s, r) => {
      if (own) before.call(m, s, r); Object.assign(s.uniforms, U); const K = KIND[kind](o);surfaceLayer(K,kind);
      s.vertexShader = 'varying vec3 vGw,vGl,vGn;\n' + s.vertexShader.replace('#include <project_vertex>', `#include <project_vertex>
      {vec4 gw=vec4(transformed,1.);vec3 gn=objectNormal;
      #ifdef USE_INSTANCING
       gw=instanceMatrix*gw;gn=mat3(instanceMatrix)*gn;
      #endif
      vGl=transformed;vGw=(modelMatrix*gw).xyz;vGn=mat3(modelMatrix)*gn;}`);
      let f = `#define GL ${G.P.lv}\nvarying vec3 vGw,vGl,vGn;uniform float uGWet,uGRain,uGT;uniform sampler2D uSurface,uContact;\n` + NOISE + BEAD + s.fragmentShader;
      f = f.replace('#include <color_fragment>', '#include <color_fragment>\n' + K.c); if (K.r) f = f.replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\n' + K.r);
      if (G.P.lv && K.n) f = f.replace('#include <normal_fragment_maps>', '#include <normal_fragment_maps>\n' + K.n);
      if (G.P.lv && K.cc) f = f.replace('#include <clearcoat_normal_fragment_maps>', '#include <clearcoat_normal_fragment_maps>\n#ifdef USE_CLEARCOAT\n' + K.cc + '\n#endif');
      if (K.l) f = f.replace('#include <lights_fragment_begin>', '#include <lights_fragment_begin>\n' + K.l);
      s.fragmentShader = f;
    };
    m.customProgramCacheKey = () => 'gfx' + G.P.lv + tag + oldKey; m.needsUpdate = true; return m;
  };

  /* ================= picture steps ================= */
  const tri = new THREE.Mesh(new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute([-1, -1, 0, 3, -1, 0, -1, 3, 0], 3))), qs = new THREE.Scene(), qc = new THREE.Camera(); tri.frustumCulled = false; qs.add(tri);
  const VS = 'varying vec2 vU;void main(){vU=position.xy*.5+.5;gl_Position=vec4(position.xy,0.,1.);}';
  const pass = (fs, uniforms, defines = {}, extra = {}) => new THREE.ShaderMaterial({ vertexShader: VS, fragmentShader: 'varying vec2 vU;\n' + fs, uniforms, defines, depthTest: false, depthWrite: false, toneMapped: false, ...extra });
  const draw = (m, rt) => { tri.material = m; renderer.setRenderTarget(rt); renderer.render(qs, qc); };
  const mkRT = (o = {}) => new THREE.WebGLRenderTarget(4, 4, { type: THREE.HalfFloatType, depthBuffer: false, ...o });
  let rtS = null, rtA = null, rtB = null, mips = [], size = [0, 0];
  const V2 = () => ({ value: new THREE.Vector2() });
  const DU = { tD: { value: null }, uP: { value: new THREE.Vector4() }, uNF: V2(), uFog: { value: 0 }, uR: V2(), uAR: { value: 160 } };
  const DEPTH = `uniform sampler2D tD;uniform vec4 uP;uniform vec2 uNF,uR;uniform float uFog,uAR;
   float lin(float d){return uNF.x*uNF.y/(uNF.y-d*(uNF.y-uNF.x));}
   vec3 pos(vec2 u){float z=lin(textureLod(tD,u,0.).r);return vec3(((u*2.-1.)+uP.zw)*uP.xy*z,-z);}`;
  const aoM = pass(DEPTH + `
   void main(){float d=textureLod(tD,vU,0.).r,z=lin(d);if(d>.99999||z>uAR){gl_FragColor=vec4(1.,min(z,6e4),0.,1.);return;}
    vec2 px=1./uR;vec3 P=pos(vU),l=P-pos(vU-vec2(px.x,0.)),r=pos(vU+vec2(px.x,0.))-P,b=P-pos(vU-vec2(0.,px.y)),t=pos(vU+vec2(0.,px.y))-P;
    vec3 N=normalize(cross(abs(l.z)<abs(r.z)?l:r,abs(b.z)<abs(t.z)?b:t)),V=normalize(-P);
    float R=clamp(z*.044,.65,4.),rp=min(R/(z*uP.y)*.5,.16);if(rp*uR.y<1.5){gl_FragColor=vec4(1.,z,0.,1.);return;}
    float n1=fract(52.9829189*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715)))),n2=fract(n1*7.13+.31),ao=0.;
    for(int s=0;s<SLICES;s++){float ph=3.14159265*(float(s)+n1)/float(SLICES);vec2 om=vec2(cos(ph),sin(ph));vec3 dv=vec3(om,0.),od=dv-dot(dv,V)*V,ax=normalize(cross(dv,V)),pn=N-ax*dot(N,ax);
     float pl=max(length(pn),1e-4),cn=clamp(dot(pn,V)/pl,0.,1.),n=sign(dot(od,pn))*acos(cn),l0=cos(n+1.5707963),l1=cos(n-1.5707963),c0=l0,c1=l1;
     for(int j=0;j<STEPS;j++){float q=(float(j)+n2)/float(STEPS);q=q*q+1.3/(rp*uR.y);vec2 o=om*rp*q*vec2(uR.y/uR.x,1.);
      vec3 a=pos(vU+o)-P,e=pos(vU-o)-P;float la=length(a),le=length(e);c0=max(c0,mix(l0,dot(a,V)/max(la,.0001),clamp((1.-la/R)*2.2,0.,1.)));c1=max(c1,mix(l1,dot(e,V)/max(le,.0001),clamp((1.-le/R)*2.2,0.,1.)));}
     float h0=n+clamp(-acos(clamp(c1,-1.,1.))-n,-1.5707963,1.5707963),h1=n+clamp(acos(clamp(c0,-1.,1.))-n,-1.5707963,1.5707963);
     ao+=pl*(2.*cn+2.*h0*sin(n)-cos(2.*h0-n)+2.*h1*sin(n)-cos(2.*h1-n))*.25;}
    ao=clamp(ao/float(SLICES),0.,1.);float f=uFog*z;ao=mix(1.,ao,(1.-smoothstep(uAR*.55,uAR,z))*exp(-f*f));gl_FragColor=vec4(ao,z,0.,1.);}`, DU, { SLICES: 2, STEPS: 3 });
  const blurU = { tA: { value: null }, uD: V2() };
  const blurM = pass(`uniform sampler2D tA;uniform vec2 uD;void main(){vec2 c=texture2D(tA,vU).rg;float s=c.r*.3,w=.3;for(int i=-3;i<=3;i++){if(i==0)continue;vec2 q=texture2D(tA,vU+uD*float(i)).rg;float k=exp(-float(i*i)*.12)*exp(-abs(q.g-c.g)/(.012*c.g+.04))*.3;s+=q.r*k;w+=k;}gl_FragColor=vec4(s/w,c.g,0.,1.);}`, blurU);
  const dnU = { tA: { value: null }, uPx: V2(), uE: { value: 1 }, uFirst: { value: 0 } };
  const downM = pass(`uniform sampler2D tA;uniform vec2 uPx;uniform float uE,uFirst;vec3 T(vec2 o){vec3 c=min(max(texture2D(tA,vU+o*uPx).rgb,vec3(0.)),vec3(24.));if(uFirst>.5){float l=max(c.r,max(c.g,c.b))*uE;c*=max(l-1.15,0.)/max(l,1e-3);c/=1.+.12*l;}return c;}
   void main(){vec3 c=T(vec2(0.))*.125+(T(vec2(-2.,2.))+T(vec2(2.,2.))+T(vec2(-2.,-2.))+T(vec2(2.,-2.)))*.03125+(T(vec2(0.,2.))+T(vec2(0.,-2.))+T(vec2(-2.,0.))+T(vec2(2.,0.)))*.0625+(T(vec2(-1.,1.))+T(vec2(1.,1.))+T(vec2(-1.,-1.))+T(vec2(1.,-1.)))*.125;gl_FragColor=vec4(max(c,0.),1.);}`, dnU);
  const upU = { tA: { value: null }, uPx: V2() };
  const upM = pass(`uniform sampler2D tA;uniform vec2 uPx;void main(){vec3 c=texture2D(tA,vU).rgb*4.;for(int i=0;i<4;i++){vec2 o=i==0?vec2(1.,0.):i==1?vec2(0.,1.):i==2?vec2(-1.,0.):vec2(0.,-1.);c+=texture2D(tA,vU+o*uPx).rgb*2.+texture2D(tA,vU+(o+o.yx*vec2(-1.,1.))*uPx).rgb;}gl_FragColor=vec4(c/16.,1.);}`, upU, {}, { blending: THREE.AdditiveBlending, transparent: true });
  const outU = { tS: { value: null }, tA: { value: null }, tB: { value: null }, uAO: { value: 1 }, uB: { value: 0 }, uAPx: V2(), ...DU };
  // the only place where the HDR picture becomes a screen picture: exposure + ACES + sRGB once, then a tiny dither against colour bands
  const outM = pass(DEPTH + `uniform sampler2D tS,tA,tB;uniform float uAO,uB;uniform vec2 uAPx;
   void main(){vec3 c=min(max(texture2D(tS,vU).rgb,vec3(0.)),vec3(200.));float z=lin(textureLod(tD,vU,0.).r),w=0.,a=0.;for(int i=0;i<4;i++){vec2 o=(vec2(float(i%2),float(i/2))-.5)*uAPx;vec2 q=texture2D(tA,vU+o).rg;float k=1./(abs(q.g-z)/(.01*z+.02)+.05);a+=q.r*k;w+=k;}
    a=mix(1.,a/max(w,.00001),uAO);float l=dot(c,vec3(.2126,.7152,.0722));vec3 t=c/max(l,1e-3);a=mix(a,1.,smoothstep(1.2,3.,l));c*=mix(vec3(a),vec3(a)*(1.+(1.-a)*.35*clamp(t,0.,1.6)),.8);
    c+=texture2D(tB,vU).rgb*uB;
    // Linear-light split toning with a soft highlight shoulder and peripheral falloff.
    float Y=dot(c,vec3(.2126,.7152,.0722));
    vec3 grade=mix(vec3(.955,1.005,1.045),vec3(1.043,1.012,.974),smoothstep(.05,.75,Y));
    vec2 nd=vU-.5;float peripheral=smoothstep(.08,.51,dot(nd,nd));
    c*=grade*(1.-.088*peripheral);
    c=mix(c,vec3(Y),.065*smoothstep(1.8,6.,Y));
    gl_FragColor=vec4(max(c,0.),1.);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
    gl_FragColor.rgb+=(fract(52.9829189*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))))-.5)/255.;}`, outU, {}, { toneMapped: true });

  const free = () => { for (const r of [rtS, rtA, rtB, ...mips]) if (r) { r.depthTexture?.dispose(); r.dispose(); } rtS = rtA = rtB = null; mips = []; size = [0, 0]; };
  function resize(w, h) {
    if (rtS && size[0] === w && size[1] === h) return; size = [w, h];
    if (!rtS) {
      rtS = mkRT({ depthBuffer: true, samples: G.P.msaa }); rtS.depthTexture = new THREE.DepthTexture(4, 4, THREE.UnsignedIntType); rtS.depthTexture.minFilter = rtS.depthTexture.magFilter = THREE.NearestFilter;
      rtA = mkRT({ minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter }); rtB = mkRT({ minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter }); for (let i = 0; i < G.P.bloom; i++) mips.push(mkRT());
    }
    rtS.setSize(w, h); const hw = Math.max(2, w >> 1), hh = Math.max(2, h >> 1); rtA.setSize(hw, hh); rtB.setSize(hw, hh); mips.forEach((m, i) => m.setSize(Math.max(2, w >> (i + 1)), Math.max(2, h >> (i + 1))));
  }
  const ds = new THREE.Vector2();
  G.render = cam => {
    renderer.getDrawingBufferSize(ds); resize(Math.max(4, Math.round(ds.x * G.scale)), Math.max(4, Math.round(ds.y * G.scale)));
    renderer.setRenderTarget(rtS); cull(cam, G.P.lv > 1 ? 330 : 240, () => renderer.render(scene, cam));
    const e = cam.projectionMatrix.elements, sh = renderer.shadowMap.autoUpdate; DU.tD.value = rtS.depthTexture; DU.uP.value.set(1 / e[0], 1 / e[5], e[8], e[9]); DU.uNF.value.set(cam.near, cam.far); DU.uFog.value = scene.fog ? scene.fog.density : 0; DU.uR.value.set(rtA.width, rtA.height); DU.uAR.value = G.P.lv > 1 ? 220 : 130;
    renderer.shadowMap.autoUpdate = false;
    draw(aoM, rtA); blurU.tA.value = rtA.texture; blurU.uD.value.set(1 / rtA.width, 0); draw(blurM, rtB); blurU.tA.value = rtB.texture; blurU.uD.value.set(0, 1 / rtA.height); draw(blurM, rtA);
    dnU.uE.value = renderer.toneMappingExposure; let src = rtS; mips.forEach((m, i) => { dnU.tA.value = src.texture; dnU.uPx.value.set(1 / src.width, 1 / src.height); dnU.uFirst.value = i ? 0 : 1; draw(downM, m); src = m; });
    const ac = renderer.autoClear; renderer.autoClear = false; for (let i = mips.length - 1; i > 0; i--) { upU.tA.value = mips[i].texture; upU.uPx.value.set(1 / mips[i].width, 1 / mips[i].height); draw(upM, mips[i - 1]); } renderer.autoClear = ac;
    outU.tS.value = rtS.texture; outU.tA.value = rtA.texture; outU.tB.value = mips[0].texture; outU.uAPx.value.set(1 / rtA.width, 1 / rtA.height); outU.uAO.value = G.ao; outU.uB.value = G.bloom * (1 + 1.4 * WX.night); draw(outM, null);
    renderer.shadowMap.autoUpdate = sh;
  };

  /* ---------- things too small to see are not drawn (only for the main view and its mirror image, never for the junction cameras) ---------- */
  let cullL = [], cullT = 0; const cc0 = new THREE.Vector3();
  const cull = (cam, k, fn) => {
    if (performance.now() > cullT) { cullT = performance.now() + 4000; cullL = []; const imp = new Set(); for (const g of E.important()) if (g) g.traverse(c => imp.add(c)); scene.traverse(o => { if (!o.isMesh || o.isInstancedMesh || !o.frustumCulled || !o.geometry.attributes.position) return; const g = o.geometry; if (!g.boundingSphere) g.computeBoundingSphere(); const s = o.matrixWorld.elements, r = g.boundingSphere.radius * Math.hypot(s[4], s[5], s[6]); if (r < 14) cullL.push([o, imp.has(o) ? r * 3 : r]); }); }   // traffic lights stay visible three times farther
    const p = cam.position, zoom = cam.projectionMatrix.elements[5] / 1.92, off = [];
    for (const q of cullL) { const o = q[0]; if (!o.visible) continue; cc0.copy(o.geometry.boundingSphere.center).applyMatrix4(o.matrixWorld); if (cc0.distanceToSquared(p) > (q[1] * k * zoom) ** 2) { o.visible = false; off.push(o); } }
    try { fn(); } finally { for (const o of off) o.visible = true; }
  };
  G.direct = cam => cull(cam, 170, () => renderer.render(scene, cam));   // Low: straight to the screen
  WX.mirrorDraw = (cam, fn) => cull(cam, 75, fn);
  /* builds all shader programs while the loading screen is still up, on several processor cores where the browser can */
  G.warm = async (cam, cameras) => {
    const go = async () => { try { await Promise.race([renderer.compileAsync(scene, cam), new Promise(r => setTimeout(r, 20000))]); } catch (_) { } };
    if (cameras && G.P.post) await go();   // junction-camera pictures use the screen version of every shader
    if (G.P.post) { resize(64, 64); renderer.setRenderTarget(rtS); } await go(); renderer.setRenderTarget(null); if (G.P.post) G.render(cam);   // also builds the shadow, shading and glow steps
  };

  /* ================= surroundings that cars reflect ================= */
  let cube = null, pr = [null, null], face = -1, tick = 0, at0 = new THREE.Vector3(1e9), want = new THREE.Vector3(), dirty = true, age = 0; const fw = new THREE.Vector3();
  G.refresh = () => { dirty = true; };
  G.carMats = [];
  const useEnv = t => { G.envTex = t; for (const m of G.carMats) if (m) m.envMap = t || scene.environment; };
  G.envFor = m => (G.envTex && G.carMats.includes(m) ? G.envTex : null);
  const dropProbe = () => { useEnv(null); if (cube) { cube.renderTarget.dispose(); cube = null; } pr.forEach(r => r && r.dispose()); pr = [null, null]; face = -1; dirty = true; at0.set(1e9, 0, 0); };
  G.probe = (cam, dt) => {
    const n = G.P.probe; if (!n) return; age += dt; if (cam.position.y > 70) { face=-1; if (G.envTex) useEnv(null); dirty = true; return; }
    if (face < 0) {
      cam.getWorldDirection(fw); fw.y = 0; fw.normalize(); want.copy(cam.position).addScaledVector(fw, Math.min(13, 4 + cam.position.y)); want.y = RY + 1.5; if (E.solid(want.x, want.z)) { want.x = cam.position.x; want.z = cam.position.z; if (E.solid(want.x, want.z)) want.y = cam.position.y; }
      if (!dirty && want.distanceTo(at0) < 9 && age < 25) return; if (age < .5 && G.envTex && !dirty) return; dirty = false; age = 0; at0.copy(want); face = 0; tick = 0;
      if (!cube) { cube = new THREE.CubeCamera(.4, 900, new THREE.WebGLCubeRenderTarget(n, { type: THREE.HalfFloatType })); cube.coordinateSystem = renderer.coordinateSystem; cube.updateCoordinateSystem(); }
      cube.position.copy(want); cube.updateMatrixWorld(true);
    }
    if (tick++ % G.P.every && G.envTex) return;
    const hide = E.hideInProbe().filter(o => o && o.visible), au = renderer.shadowMap.autoUpdate, sky = E.sky.position.clone(); hide.forEach(o => o.visible = false); E.sky.position.copy(want); E.sky.updateMatrixWorld(); renderer.shadowMap.autoUpdate = false;
    const previousTarget = renderer.getRenderTarget();
    try { WX.plain(() => { const all = 1; for (let k = 0; k < all && face < 6; k++, face++) { renderer.setRenderTarget(cube.renderTarget, face); const cf = cube.children[face]; cull({ position: want, projectionMatrix: cf.projectionMatrix }, 60, () => renderer.render(scene, cf)); } });
    } finally {
      renderer.setRenderTarget(previousTarget);
      renderer.shadowMap.autoUpdate = au;
      hide.forEach(o => o.visible = true);
      E.sky.position.copy(sky);
      E.sky.updateMatrixWorld();
    }
    if (face === 6) { face = -1; const t = pmrem.fromCubemap(cube.renderTarget.texture, pr[1]); pr = [t, pr[0]]; useEnv(t.texture); }
  };

  /* ================= profiles ================= */
  let slow = 0, fast = 0, hold = 0, tried = 0;
  G.setProfile = name => {
    G.name = PROFILES[name] ? name : 'high'; const lv = G.P.lv; G.P = PROFILES[G.name]; G.ao=G.name==='ultra'?.84:G.name==='medium'?.60:.73;
    G.bloom=G.name==='medium'?.026:G.name==='ultra'?.048:.038;
    G.scale = 1; slow = fast = tried = 0; hold = 3; free(); dropProbe(); WX.linear = !!G.P.post;   // the mirror image then has the same colour handling as the main picture, so no shader has to be swapped inside a frame
    aoM.defines.SLICES = G.P.slices || 2; aoM.defines.STEPS = G.P.steps || 3; aoM.needsUpdate = true; for (const m of G.coats) m.clearcoat = G.P.lv ? 1 : 0;
    if (lv !== G.P.lv) for (const m of hooked) m.needsUpdate = true; return G.P;
  };
  G.coats = [];
  /* called once per frame with the smoothed frame time; draws smaller when the computer cannot keep up, larger again when it can */
  G.frame = (dt, ms) => {
    U.uGT.value = (U.uGT.value + dt) % 1000; U.uGWet.value = WX.cur.wet; U.uGRain.value = cl(WX.cur.n / 4000); G.post = G.P.post; WX.renderScale=G.scale;
    if (!G.auto || !G.P.post || dt <= 0) return; hold -= dt; if (hold > 0) return;
    if (tried) { const t = tried; tried = 0; if (ms > t.ms * .94) { G.scale = t.from; hold = 25; return; } }   // a smaller picture did not help: the graphics chip is not what is slow, so keep it sharp
    if (ms > 30) { slow += dt; fast = 0; } else if (ms < 18) { fast += dt; slow = 0; } else slow = fast = 0;
    if (slow > 1.2 && G.scale > .55) { tried = { ms, from: G.scale }; G.scale = Math.max(.55, G.scale - (ms > 45 ? .2 : .12)); slow = 0; hold = 1.6; } else if (fast > 6 && G.scale < 1) { G.scale = Math.min(1, G.scale + .1); fast = 0; hold = 6; }
  };
  G.post = G.P.post; return G;
};
