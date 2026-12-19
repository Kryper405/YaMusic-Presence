(() => {
  const api = window.externalAPI;
  const session = navigator.mediaSession;
  const metadata = session?.metadata;
  const audio = [...document.querySelectorAll('audio,video')].find(a => a.duration > 0);
  let track = null, progress = {};
  try { track = api?.getCurrentTrack(); progress = api?.getProgress() || {}; } catch (_) {}
  const title = track?.title || metadata?.title;
  const artist = track?.artists?.map(a => a.title).join(', ') || metadata?.artist;
  let playing = session?.playbackState === 'playing';
  if (audio) playing = !audio.paused && !audio.ended;
  try { if (api) playing = api.isPlaying(); } catch (_) {}
  let position = audio?.currentTime || progress.position || 0;
  let duration = audio?.duration || progress.duration || (track?.durationMs || 0)/1000;
  // Новый сайт держит Audio вне DOM; используем видимые элементы плеера.
  const bar = document.querySelector('[aria-label="Плеер"], [aria-label="Player"], [class*="PlayerBarDesktop_root"], [class*="PlayerBar_root"], [class*="player-bar_root"], .player-controls') || document.querySelector('footer');
  if (bar) {
    const labels = [...bar.querySelectorAll('button')].map(b => b.getAttribute('aria-label') || b.title || '');
    if (labels.some(s => /^(пауза|pause|приостановить)/i.test(s))) playing = true;
    else if (labels.some(s => /^(воспроизвести|play|продолжить)/i.test(s))) playing = false;
    const times = (bar.innerText || '').match(/\b\d{1,2}:\d{2}(?::\d{2})?\b/g) || [];
    const seconds = s => s.split(':').reduce((a,b) => a*60+Number(b),0);
    if (!duration && times.length >= 2) {
      position = seconds(times[0]); duration = seconds(times[1]);
    }
  }
  // Сохраняем позицию, которую сайт передаёт macOS при следующем обновлении.
  if (session && !window.__ymDiscordPositionHook && session.setPositionState) {
    const original = session.setPositionState.bind(session);
    try {
      session.setPositionState = function(state) {
        window.__ymDiscordPosition = state ? {...state, at: Date.now(), title: navigator.mediaSession.metadata?.title} : null;
        return original(state);
      };
      window.__ymDiscordPositionHook = true;
    } catch (_) {}
  }
  const saved = window.__ymDiscordPosition;
  if (!duration && saved && saved.title === title) {
    duration = saved.duration || 0;
    position = (saved.position || 0) + (playing ? (Date.now()-saved.at)/1000*(saved.playbackRate || 1) : 0);
  }
  let cover = track?.cover;
  if (cover) cover = 'https://' + cover.replace(/^https?:\/\//, '').replace('%%', '400x400');
  else cover = metadata?.artwork?.[0]?.src;
  return JSON.stringify({title: title || '', artist: artist || '', playing: !!playing,
    cover: cover || '', position: Number.isFinite(position) ? position : 0,
    duration: Number.isFinite(duration) ? duration : 0});
})()
