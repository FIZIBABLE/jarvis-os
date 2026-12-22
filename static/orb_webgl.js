/* Museum-Grade Volumetric 3D WebGL GLSL Shader Orb — Domain-Warped Plasma + Chromatic Fresnel + Audio FFT */

(function attachJarvisOrb() {
  const VERT = `
    attribute vec2 a_pos;
    varying vec2 v_uv;
    void main() {
      v_uv = a_pos * 0.5 + 0.5;
      gl_Position = vec4(a_pos, 0.0, 1.0);
    }
  `;

  const FRAG = `
    precision highp float;
    varying vec2 v_uv;
    uniform float u_time;
    uniform float u_energy;
    uniform float u_thinking;
    uniform vec3 u_colA;
    uniform vec3 u_colB;
    uniform vec3 u_colCore;

    float hash(vec3 p) {
      p = fract(p * 0.3183099 + vec3(0.11, 0.23, 0.37));
      p *= 17.0;
      return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
    }

    float noise(vec3 x) {
      vec3 i = floor(x);
      vec3 f = fract(x);
      f = f * f * (3.0 - 2.0 * f);
      return mix(
        mix(mix(hash(i + vec3(0,0,0)), hash(i + vec3(1,0,0)), f.x),
            mix(hash(i + vec3(0,1,0)), hash(i + vec3(1,1,0)), f.x), f.y),
        mix(mix(hash(i + vec3(0,0,1)), hash(i + vec3(1,0,1)), f.x),
            mix(hash(i + vec3(0,1,1)), hash(i + vec3(1,1,1)), f.x), f.y),
        f.z
      );
    }

    float fbm(vec3 p) {
      float v = 0.0;
      float a = 0.52;
      for (int i = 0; i < 4; i++) {
        v += a * noise(p);
        p = p * 2.04 + vec3(11.3, 7.1, 5.7);
        a *= 0.49;
      }
      return v;
    }

    void main() {
      vec2 p = (v_uv - 0.5) * 2.55;
      float r = length(p);
      float t = u_time;
      float e = clamp(u_energy, 0.0, 1.4);
      float ang = atan(p.y, p.x);

      // Subtle liquid harmonic surface ripple driven by real-time audio FFT
      float ripple = sin(ang * 4.0 + t * 2.4) * 0.015 * (0.28 + e * 2.3)
                   + cos(ang * 7.0 - t * 3.1) * 0.009 * (0.22 + e * 2.0)
                   + sin(ang * 2.0 - t * 1.5) * 0.012 * e;
      float sphereR = 0.70 + e * 0.085 + ripple;

      // Soft OLED atmospheric bloom around the sphere
      float aura = exp(-max(0.0, r - sphereR * 0.74) * (3.25 - e * 0.65));
      vec3 auraCol = mix(u_colA, u_colB, 0.5 + 0.5 * sin(t * 0.65 + ang * 1.5));
      vec3 col = auraCol * aura * (0.40 + e * 0.44);
      float alpha = clamp(aura * (0.52 + e * 0.36), 0.0, 1.0);

      if (r < sphereR) {
        float z = sqrt(max(0.0001, sphereR * sphereR - r * r));
        vec3 n = normalize(vec3(p, z));

        // Dual-axis rotating domain-warped 3D volumetric silk plasma
        float rot1 = t * (0.26 + e * 0.48);
        float rot2 = -t * (0.19 + e * 0.32);
        mat2 rm1 = mat2(cos(rot1), -sin(rot1), sin(rot1), cos(rot1));
        mat2 rm2 = mat2(cos(rot2), -sin(rot2), sin(rot2), cos(rot2));

        vec3 sp = n * (2.15 + e * 0.65);
        sp.xz = rm1 * sp.xz;
        sp.yz = rm2 * sp.yz;

        float q1 = fbm(sp + vec3(0.0, t * 0.32, -t * 0.22));
        float q2 = fbm(sp * 1.65 + vec3(q1 * 2.1, -t * 0.45, q1 * 1.5));
        float q3 = fbm(sp * 2.4 - vec3(q2 * 1.6, q1 * 1.3, t * 0.38));

        // Razor-sharp glowing energy silk ridges
        float ridge1 = pow(clamp(1.0 - abs(q2 * 2.0 - 1.0), 0.0, 1.0), 2.8);
        float ridge2 = pow(clamp(1.0 - abs(q3 * 2.0 - 1.0), 0.0, 1.0), 3.4);

        // Chromatic Fresnel glass rim (subtle RGB prismatic edge on OLED black)
        float ndv = clamp(n.z, 0.0, 1.0);
        float fresR = pow(1.0 - ndv, 2.35);
        float fresG = pow(1.0 - ndv, 2.75);
        float fresB = pow(1.0 - ndv, 3.25);
        vec3 chromaticRim = vec3(fresR, fresG, fresB) * mix(u_colB, vec3(1.0), 0.48);

        // Deep obsidian interior + dramatic high-contrast luminous energy filaments (never washed-out white)
        float core = exp(-r * r * (4.6 - e * 0.9));
        vec3 body = mix(vec3(0.01, 0.02, 0.04), u_colA * 0.62, smoothstep(0.32, 0.86, q1));
        body += mix(u_colA, u_colB, 0.72) * ridge1 * (0.68 + e * 0.72);
        body += u_colCore * ridge2 * (0.34 + e * 0.52);
        body += u_colB * core * (0.28 + e * 0.36);
        body += chromaticRim * (0.82 + e * 0.55);

        // Crisp subtle overhead glass specular highlight
        vec3 lightDir = normalize(vec3(-0.36, 0.48, 0.80));
        float spec = pow(max(dot(n, lightDir), 0.0), 44.0);
        body += vec3(0.92, 0.97, 1.0) * spec * 0.34;

        // Subtle filmic tone mapping so highlights stay rich and silky
        body = body / (body + vec3(0.68));

        float edge = smoothstep(sphereR, sphereR - 0.022, r);
        col = mix(col, body, edge);
        alpha = max(alpha, edge);
      }

      // Precision HUD orbital micro-arcs (subtle in idle, energized during thinking/tools)
      float ringR1 = sphereR + 0.14 + e * 0.025;
      float ringD1 = abs(r - ringR1);
      float arcMask1 = smoothstep(0.15, 0.65, sin(ang * 2.0 - t * (1.1 + u_thinking * 2.8)));
      float ring1 = smoothstep(0.009, 0.0, ringD1) * arcMask1 * (0.28 + e * 0.35 + u_thinking * 0.45);

      float ringR2 = sphereR + 0.21 + e * 0.03;
      float ringD2 = abs(r - ringR2);
      float arcMask2 = smoothstep(0.45, 0.85, sin(ang * 3.0 + t * (1.8 + u_thinking * 3.6)));
      float ring2 = smoothstep(0.007, 0.0, ringD2) * arcMask2 * (0.14 + u_thinking * 0.52);

      vec3 ringCol = mix(u_colB, vec3(1.0), 0.45);
      col += ringCol * (ring1 + ring2);
      alpha = clamp(alpha + ring1 + ring2, 0.0, 1.0);

      gl_FragColor = vec4(col, alpha);
    }
  `;

  function createWebGLOrb(canvas) {
    const gl = canvas.getContext("webgl", { alpha: true, antialias: true, premultipliedAlpha: false });
    if (!gl) return createFallback2DOrb(canvas);

    function compile(type, src) {
      const sh = gl.createShader(type);
      gl.shaderSource(sh, src);
      gl.compileShader(sh);
      return sh;
    }

    const prog = gl.createProgram();
    gl.attachShader(prog, compile(gl.VERTEX_SHADER, VERT));
    gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, FRAG));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return createFallback2DOrb(canvas);

    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]), gl.STATIC_DRAW);

    const locPos = gl.getAttribLocation(prog, "a_pos");
    const uTime = gl.getUniformLocation(prog, "u_time");
    const uEnergy = gl.getUniformLocation(prog, "u_energy");
    const uThinking = gl.getUniformLocation(prog, "u_thinking");
    const uColA = gl.getUniformLocation(prog, "u_colA");
    const uColB = gl.getUniformLocation(prog, "u_colB");
    const uColCore = gl.getUniformLocation(prog, "u_colCore");

    let curA = [0.04, 0.34, 0.80], curB = [0.22, 0.78, 0.99], curCore = [0.85, 0.97, 1.0];
    let curEnergy = 0.08;
    let curThink = 0.0;
    let simTime = 0;
    let lastTs = performance.now();

    function resize() {
      const rect = canvas.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const w = Math.max(120, Math.round((rect.width || 270) * dpr));
      const h = Math.max(120, Math.round((rect.height || 270) * dpr));
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      gl.viewport(0, 0, canvas.width, canvas.height);
    }

    function lerp3(cur, tgt, k) {
      cur[0] += (tgt[0] - cur[0]) * k;
      cur[1] += (tgt[1] - cur[1]) * k;
      cur[2] += (tgt[2] - cur[2]) * k;
    }

    function render(state, theme, audioLevel) {
      resize();
      const now = performance.now();
      const dt = Math.min(0.05, (now - lastTs) / 1000);
      lastTs = now;

      let tgtA = theme === "ultron" ? [0.85, 0.04, 0.04] : theme === "rose" ? [0.76, 0.07, 0.27] : [0.03, 0.32, 0.76];
      let tgtB = theme === "ultron" ? [1.0, 0.26, 0.08] : theme === "rose" ? [0.99, 0.38, 0.54] : [0.22, 0.76, 0.99];
      let tgtCore = theme === "ultron" ? [1.0, 0.78, 0.55] : theme === "rose" ? [1.0, 0.86, 0.90] : [0.86, 0.97, 1.0];
      let tgtEnergy = 0.07 + Math.sin(now * 0.0017) * 0.025;
      let tgtThink = 0.0;
      let speed = 1.0;

      if (state === "ambient") {
        // Subtle listening standby for wake word "Jarvisi"
        tgtEnergy = 0.11 + audioLevel * 0.25;
        speed = 1.15;
      } else if (state === "listening") {
        tgtA = [0.02, 0.56, 0.90];
        tgtB = [0.16, 0.95, 0.99];
        tgtCore = [0.94, 1.0, 1.0];
        tgtEnergy = 0.24 + audioLevel * 1.2;
        speed = 1.8;
      } else if (state === "thinking" || state === "tool_calling") {
        tgtA = [0.85, 0.44, 0.04];
        tgtB = [1.0, 0.76, 0.24];
        tgtCore = [1.0, 0.96, 0.84];
        tgtEnergy = 0.44 + Math.sin(now * 0.007) * 0.12;
        tgtThink = 1.0;
        speed = 2.65;
      } else if (state === "speaking") {
        tgtA = theme === "ultron" ? [0.95, 0.08, 0.06] : theme === "rose" ? [0.88, 0.12, 0.38] : [0.03, 0.62, 0.58];
        tgtB = theme === "ultron" ? [1.0, 0.42, 0.14] : theme === "rose" ? [1.0, 0.52, 0.66] : [0.22, 0.94, 0.84];
        tgtCore = [0.95, 1.0, 0.99];
        tgtEnergy = 0.20 + audioLevel * 1.25;
        speed = 1.95;
      }

      simTime += dt * speed;
      lerp3(curA, tgtA, 0.075);
      lerp3(curB, tgtB, 0.075);
      lerp3(curCore, tgtCore, 0.075);
      curEnergy += (tgtEnergy - curEnergy) * 0.20;
      curThink += (tgtThink - curThink) * 0.08;

      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.useProgram(prog);
      gl.bindBuffer(gl.ARRAY_BUFFER, buf);
      gl.enableVertexAttribArray(locPos);
      gl.vertexAttribPointer(locPos, 2, gl.FLOAT, false, 0, 0);

      gl.uniform1f(uTime, simTime);
      gl.uniform1f(uEnergy, curEnergy);
      gl.uniform1f(uThinking, curThink);
      gl.uniform3fv(uColA, curA);
      gl.uniform3fv(uColB, curB);
      gl.uniform3fv(uColCore, curCore);
      gl.drawArrays(gl.TRIANGLES, 0, 6);
    }

    return { render };
  }

  function createFallback2DOrb(canvas) {
    const ctx = canvas.getContext("2d");
    return {
      render(state, theme, audioLevel) {
        const w = (canvas.width = 260);
        const h = (canvas.height = 260);
        ctx.clearRect(0, 0, w, h);
        const col = state === "thinking" || state === "tool_calling" ? "245,158,11" : theme === "ultron" ? "239,68,68" : theme === "rose" ? "244,63,94" : "56,189,248";
        const r = 66 + audioLevel * 30;
        const g = ctx.createRadialGradient(130, 130, 10, 130, 130, r + 38);
        g.addColorStop(0, "#ffffff");
        g.addColorStop(0.45, `rgba(${col},0.85)`);
        g.addColorStop(1, `rgba(${col},0)`);
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(130, 130, r + 38, 0, Math.PI * 2);
        ctx.fill();
      },
    };
  }

  window.createJarvisWebGLOrb = createWebGLOrb;
})();
