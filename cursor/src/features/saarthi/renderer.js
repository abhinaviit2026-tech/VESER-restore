import { loadArtwork, makeParticles } from './particles.js';
import { particleVertex, particleFragment, bloomVertex, bloomFragment } from './shaders.js';

function compile(gl, type, source) {
  const shader = gl.createShader(type);
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (gl.getShaderParameter(shader, gl.COMPILE_STATUS)) return shader;
  const message = gl.getShaderInfoLog(shader);
  gl.deleteShader(shader);
  throw new Error(message);
}

function link(gl, vertex, fragment) {
  const vertexShader = compile(gl, gl.VERTEX_SHADER, vertex);
  let fragmentShader;
  try {
    fragmentShader = compile(gl, gl.FRAGMENT_SHADER, fragment);
    const program = gl.createProgram();
    gl.attachShader(program, vertexShader);
    gl.attachShader(program, fragmentShader);
    gl.linkProgram(program);
    if (gl.getProgramParameter(program, gl.LINK_STATUS)) return program;
    const message = gl.getProgramInfoLog(program);
    gl.deleteProgram(program);
    throw new Error(message);
  } finally {
    gl.deleteShader(vertexShader);
    if (fragmentShader) gl.deleteShader(fragmentShader);
  }
}

export async function startRenderer(canvas, input, signal, onError) {
  const artwork = await loadArtwork();
  if (signal.aborted) return;
  const gl = canvas.getContext('webgl2', {
    alpha: false, antialias: false, depth: false, powerPreference: 'high-performance',
  });
  if (!gl) throw new Error('WebGL 2 unavailable');

  const count = canvas.clientWidth < 700 ? 85000 : 210000;
  const particles = makeParticles(artwork, count);
  const particleProgram = link(gl, particleVertex, particleFragment);
  let bloomProgram;
  try {
    bloomProgram = link(gl, bloomVertex, bloomFragment);
  } catch (error) {
    gl.deleteProgram(particleProgram);
    throw error;
  }

  const uniforms = Object.fromEntries([
    'uTime', 'uAssemble', 'uPulse', 'uGlow', 'uDpr', 'uDensity', 'uScale',
    'uLook', 'uPointer', 'uHover', 'uModes', 'uEnergy', 'uAudio', 'uSpeech',
  ].map((name) => [name, gl.getUniformLocation(particleProgram, name)]));
  const post = Object.fromEntries(['tex', 'px', 'glow', 'formation']
    .map((name) => [name, gl.getUniformLocation(bloomProgram, name)]));
  const vao = gl.createVertexArray();
  const quad = gl.createVertexArray();
  const buffer = gl.createBuffer();
  gl.bindVertexArray(vao);
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  gl.bufferData(gl.ARRAY_BUFFER, particles, gl.STATIC_DRAW);
  for (const [name, size, offset] of [['aPos', 3, 0], ['aColor', 3, 12], ['aMeta', 2, 24]]) {
    const location = gl.getAttribLocation(particleProgram, name);
    gl.enableVertexAttribArray(location);
    gl.vertexAttribPointer(location, size, gl.FLOAT, false, 32, offset);
  }
  const frame = gl.createFramebuffer();
  const texture = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, texture);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  gl.bindFramebuffer(gl.FRAMEBUFFER, frame);
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, texture, 0);

  let animation;
  let width = 0;
  let height = 0;
  let dpr = 1;
  let scale = [1, 1];
  let last = performance.now();
  let clock = 0;
  let assembly = input.preview ? 1 : 0;
  let replayId = input.replayId;
  let introStarted = false;
  let introCompleted = false;
  let pulseAt = -Infinity;
  let seenPulse = input.pulse;
  let hover = 0;
  let audio = 0;
  let speech = 0;
  const look = [0, 0];
  const modes = [0, 0, 0];
  const voiceModes = ['listening', 'thinking', 'speaking'];
  const glow = 1.08;
  const pointCount = particles.length / 8;
  const density = (300000 / count) ** 0.25;

  function resize() {
    const cssWidth = Math.max(1, canvas.clientWidth);
    const cssHeight = Math.max(1, canvas.clientHeight);
    dpr = Math.min(window.devicePixelRatio || 1, 1.4, 1440 / cssWidth, 1100 / cssHeight);
    const nextWidth = Math.max(1, Math.round(cssWidth * dpr));
    const nextHeight = Math.max(1, Math.round(cssHeight * dpr));
    if (width === nextWidth && height === nextHeight) return;
    width = canvas.width = nextWidth;
    height = canvas.height = nextHeight;
    const aspect = width / height;
    const size = Math.min(0.94, aspect * 1.17);
    scale = [size / aspect, size];
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, width, height, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
    gl.bindFramebuffer(gl.FRAMEBUFFER, frame);
    if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) {
      throw new Error('Particle glow framebuffer unavailable');
    }
  }

  function dispose() {
    cancelAnimationFrame(animation);
    canvas.removeEventListener('webglcontextlost', contextLost);
    signal.removeEventListener('abort', dispose);
    gl.deleteFramebuffer(frame);
    gl.deleteTexture(texture);
    gl.deleteBuffer(buffer);
    gl.deleteVertexArray(vao);
    gl.deleteVertexArray(quad);
    gl.deleteProgram(particleProgram);
    gl.deleteProgram(bloomProgram);
  }

  function contextLost() {
    dispose();
    onError(new Error('Particle WebGL context lost'));
  }

  function render(now) {
    try {
      resize();
    } catch (error) {
      dispose();
      onError(error);
      return;
    }
    const elapsed = Math.max(0, (now - last) / 1000);
    const dt = Math.min(elapsed, 0.25);
    last = now;
    clock += dt;
    if (replayId !== input.replayId) {
      replayId = input.replayId;
      if (replayId) {
        assembly = 0;
        introStarted = false;
        introCompleted = false;
      }
    }
    if (!introStarted) {
      introStarted = true;
      input.onIntroStart?.(replayId, performance.timeOrigin + performance.now());
    }
    assembly = Math.min(1, assembly + elapsed / 4.3);
    if (input.pulse !== seenPulse) {
      seenPulse = input.pulse;
      pulseAt = clock;
    }
    const pulse = (clock - pulseAt) / 1.6;
    const pointer = input.pointer;
    look[0] += ((input.hover ? pointer[0] : 0) - look[0]) * Math.min(1, dt * 5);
    look[1] += ((input.hover ? pointer[1] : 0) - look[1]) * Math.min(1, dt * 5);
    hover += (Number(input.hover) - hover) * Math.min(1, dt * 6);
    for (let i = 0; i < modes.length; i++) {
      modes[i] += (Number(input.mode === voiceModes[i]) - modes[i]) * (1 - Math.exp(-dt * 5));
    }
    audio += (input.amplitude - audio) * (1 - Math.exp(-dt * 14));
    const speechTarget = input.mode === 'speaking' ? input.amplitude : 0;
    speech += (speechTarget - speech) * (1 - Math.exp(-dt * (speechTarget > speech ? 20 : 9)));

    gl.bindFramebuffer(gl.FRAMEBUFFER, frame);
    gl.viewport(0, 0, width, height);
    gl.clearColor(0, 0, 0, 1);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
    gl.useProgram(particleProgram);
    gl.bindVertexArray(vao);
    gl.uniform1f(uniforms.uTime, clock);
    gl.uniform1f(uniforms.uAssemble, assembly);
    gl.uniform1f(uniforms.uPulse, pulse < 1 ? pulse : 0);
    gl.uniform1f(uniforms.uGlow, glow);
    gl.uniform1f(uniforms.uDpr, dpr * Math.min(1.3, Math.max(0.65, Math.sqrt(height / 760))));
    gl.uniform1f(uniforms.uDensity, density);
    gl.uniform2fv(uniforms.uScale, scale);
    gl.uniform2fv(uniforms.uLook, look);
    gl.uniform2fv(uniforms.uPointer, pointer);
    gl.uniform1f(uniforms.uHover, hover);
    gl.uniform3fv(uniforms.uModes, modes);
    gl.uniform1f(uniforms.uEnergy, 0.65);
    gl.uniform1f(uniforms.uAudio, audio);
    gl.uniform1f(uniforms.uSpeech, speech);
    gl.drawArrays(gl.POINTS, 0, pointCount);

    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.disable(gl.BLEND);
    gl.useProgram(bloomProgram);
    gl.bindVertexArray(quad);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.uniform1i(post.tex, 0);
    gl.uniform2f(post.px, 1 / width, 1 / height);
    gl.uniform1f(post.glow, glow);
    gl.uniform1f(post.formation, assembly);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    if (assembly === 1 && !introCompleted) {
      introCompleted = true;
      input.onIntroComplete?.(replayId);
    }
    animation = requestAnimationFrame(render);
  }

  signal.addEventListener('abort', dispose, { once: true });
  canvas.addEventListener('webglcontextlost', contextLost);
  animation = requestAnimationFrame(render);
}
