const clips = {
  nexia: { file: 'voice-of-ui.wav', delay: 1200 },
  saarthi: { file: 'vesper-male.wav', delay: 0 },
};

export function playStartupAudio(visual, startedAt) {
  const audio = document.getElementById('vesper-startup-audio');
  const clip = clips[visual];
  const controller = new AbortController();
  const { signal } = controller;
  const base = import.meta.env.BASE_URL;
  const source = new URL(base + clip.file, document.baseURI).href;
  if (audio.src !== source) audio.src = source;
  else audio.currentTime = 0;

  const done = new Promise(resolve => {
    let usingFallback = false;
    let begin;
    let deadline;
    function finish() {
      clearTimeout(begin);
      clearTimeout(deadline);
      audio.removeEventListener('ended', finish);
      audio.removeEventListener('error', useDesktopAudio);
      signal.removeEventListener('abort', cancel);
      resolve();
    }
    function cancel() {
      audio.pause();
      finish();
    }
    async function useDesktopAudio() {
      if (signal.aborted || usingFallback) return;
      usingFallback = true;
      audio.pause();
      try {
        await fetch(`${base}__vesper/startup-audio?visual=${visual}`, { method: 'POST', signal });
      } catch {
        // Leave the wake gesture usable when Windows audio is unavailable.
      } finally {
        finish();
      }
    }

    signal.addEventListener('abort', cancel, { once: true });
    const delay = Math.max(0, startedAt + clip.delay - (performance.timeOrigin + performance.now()));
    begin = setTimeout(() => {
      audio.addEventListener('ended', finish, { once: true });
      audio.addEventListener('error', useDesktopAudio, { once: true });
      audio.play().catch(useDesktopAudio);
    }, delay);
    deadline = setTimeout(() => controller.abort(), delay + 20000);
  });

  return { done, cancel: () => controller.abort() };
}
