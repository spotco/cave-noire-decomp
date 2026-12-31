/*
 * Cave Noire Enhanced — Authentic 4-Channel Game Boy APU Synthesizer (webgame/apu.js)
 *
 * Driven directly by Konami's real Bank 7 64 Hz bytecode sequencer running inside
 * `cave_noire.wasm` (`wasm_sound_tick_64hz` + 64-byte virtual APU register buffer
 * at `wasm_get_apu_ptr()`), plus Bank 2 1-bit PCM Victory Voice WAV playback.
 */

export const SND = {
  STOP_ALL:             0x00,
  BGM_GUILD:            0x0F,
  BGM_DARK_FLOOR:       0x10,
  BGM_DARK_FLOOR_RES:   0x11,
  BGM_EXIT_DOOR:        0x12,
  BGM_EXIT_DOOR_RES:    0x13,
  BGM_DUNGEON_0:        0x14, // Monster
  BGM_DUNGEON_0_RES:    0x15,
  BGM_DUNGEON_3:        0x16, // Fairy
  BGM_DUNGEON_3_RES:    0x17,
  BGM_ENDING_FIN:       0x18,
  BGM_TITLE:            0x19,
  BGM_DUNGEON_2:        0x1A, // Orb
  BGM_DUNGEON_1:        0x1B, // Gold
  BGM_DUNGEON_1_RES:    0x1C,
  BGM_FAIRY_RESCUE:     0x1D,
  BGM_ORB_SCAN_NONE:    0x1E,
  BGM_ORB_SCAN_ORB:     0x1F,
  BGM_ORB_SCAN_SWORD:   0x20,
  BGM_ORB_SCAN_SHIELD:  0x21,
  BGM_ENDING:           0x22,
  BGM_ALL_L10_CLEAR:    0x23,
  BGM_ALL_L6_CLEAR:     0x24,
  BGM_GAME_OVER:        0x25,
  BGM_QUEST_CLEAR:      0x26,
  STOP_BGM:             0x2C,

  SFX_EXIT_APPEAR:      0x2D,
  SFX_ATTACK:           0x2E,
  SFX_TARGET_LOCK:      0x2F,
  SFX_CURSOR:           0x30,
  SFX_NAME_TYPE:        0x31,
  SFX_CURSOR_ALT:       0x32,
  SFX_LEVEL_STEP:       0x33,
  SFX_CURSOR_CONFIRM:   0x34,
  SFX_CONFIRM:          0x35,
  SFX_PICKUP_ITEM:      0x36,
  SFX_PICKUP_RARE:      0x37,
  SFX_MONSTER_KILL:     0x38,
  SFX_DROP_ITEM:        0x39,
  SFX_MON_HIT_MD:       0x3A,
  SFX_MONSTER_SWING:    0x3B,
  SFX_DEFEAT:           0x3C,
  SFX_LOADOUT_ITEM:     0x3D,
  SFX_BANNER_AV0:       0x3F,
  SFX_WATER:            0x40,
  SFX_CRUMBLE:          0x41,
  SFX_HOLE_FALL:        0x42,
  SFX_SECRET_OPEN:      0x43,
  SFX_FIRE:             0x44,
  SFX_HOLE:             0x45,
  SFX_STAIRS_ITEM:      0x46,
  SFX_BOULDER:          0x47,
  SFX_GOLD:             0x48,
  SFX_LAVA_BURN:        0x49,
  SFX_WARP:             0x4A,
  SFX_BLOCKED:          0x4B,
  SFX_CHEST_OPEN:       0x4C,
  SFX_QC_BANNER:        0x4D,
  SFX_BANNER_BELL:      0x4E,
  SFX_FLIGHT:           0x4F,
  SFX_PLAYER_POISON:    0x50,
  SFX_BANNER_AV1:       0x53,
  SFX_CLOAK:            0x54,
  SFX_LAMPLIT:          0x55,
  SFX_DARKEN:           0x56,
  SFX_LOW_HP_1:         0x57,
  SFX_MENU_OK:          0x59,
  SFX_LUCK_UP:          0x5A,
  SFX_PLAYER_HIT_0:     0x5B,
  SFX_HOLE_CRASH:       0x5C,
  SFX_PLAYER_HIT_MD:    0x5D,
  SFX_CHANGE:           0x5E,
  SFX_QC_GOLD_COIN:     0x5F,
  SFX_QC_GOLD_BAG:      0x60,
  SFX_QC_ORB_PLACE:     0x61,
  SFX_CREST_PLACE:      0x62,
  SFX_STAT_UP:          0x63,
  SFX_STAT_DOWN:        0x64,
  SFX_HP_UP:            0x65,
  SFX_VICTORY:          0x66,
  SFX_FAIRY_VANISH:     0x67,
  SFX_MON_HIT_0:        0x69,
  SFX_MON_HIT_SM:       0x6A,
  SFX_MON_HIT_LG:       0x6B,
  SFX_QC_FAIRY_POP:     0x6C,
  SFX_FAIRY_UNLOCK:     0x6D,
  SFX_LOW_HP_2:         0x6E,
  SFX_LOW_HP_3:         0x6F,
  SFX_FAIGAA:           0x70,
  SFX_PLAYER_HIT_LG:    0x71,
};

const DUNGEON_BGM_START  = [SND.BGM_DUNGEON_0, SND.BGM_DUNGEON_1, SND.BGM_DUNGEON_2, SND.BGM_DUNGEON_3];
const DUNGEON_BGM_RESUME = [SND.BGM_DUNGEON_0_RES, SND.BGM_DUNGEON_1_RES, SND.BGM_DUNGEON_2, SND.BGM_DUNGEON_3_RES];
const DUTY_RATIOS        = [0.125, 0.25, 0.5, 0.75];

function makePulseWave(ctx, duty) {
  const N = 32;
  const real = new Float32Array(N + 1);
  const imag = new Float32Array(N + 1);
  for (let n = 1; n <= N; n++) {
    imag[n] = (2 / (n * Math.PI)) * Math.sin(n * Math.PI * duty);
  }
  return ctx.createPeriodicWave(real, imag, { disableNormalization: false });
}

function makeWaveRamPeriodicWave(ctx, waveBytes) {
  // 32 4-bit samples (0..15) -> centered [-1, 1] -> 16-harmonic DFT PeriodicWave
  const samples = new Float32Array(32);
  let mean = 0;
  for (let i = 0; i < 16; i++) {
    const b = waveBytes[i];
    samples[i * 2]     = ((b >> 4) & 0xF) / 7.5 - 1.0;
    samples[i * 2 + 1] = (b & 0xF) / 7.5 - 1.0;
  }
  for (let i = 0; i < 32; i++) mean += samples[i];
  mean /= 32;
  for (let i = 0; i < 32; i++) samples[i] -= mean;

  const H = 16;
  const real = new Float32Array(H + 1);
  const imag = new Float32Array(H + 1);
  for (let k = 1; k <= H; k++) {
    let re = 0, im = 0;
    for (let n = 0; n < 32; n++) {
      const ang = (2 * Math.PI * k * n) / 32;
      re += samples[n] * Math.cos(ang);
      im -= samples[n] * Math.sin(ang);
    }
    real[k] = (2 * re) / 32;
    imag[k] = (2 * im) / 32;
  }
  return ctx.createPeriodicWave(real, imag, { disableNormalization: false });
}

function makeLfsrBuffer(ctx, sevenBit) {
  const len = sevenBit ? 127 : 32767;
  const buf = ctx.createBuffer(1, len, 44100);
  const ch = buf.getChannelData(0);
  let lfsr = 0x7FFF;
  for (let i = 0; i < len; i++) {
    const xorBit = (lfsr & 1) ^ ((lfsr >> 1) & 1);
    lfsr = (lfsr >> 1) | (xorBit << 14);
    if (sevenBit) {
      lfsr = (lfsr & ~(1 << 6)) | (xorBit << 6);
    }
    ch[i] = (lfsr & 1) ? -0.85 : 0.85;
  }
  return buf;
}

export class GameBoyApu {
  constructor() {
    this.ctx = null;
    this.wasm = null;
    this.apuPtr = 0;
    this.muted = false;
    this.ready = false;
    this.unlocked = false;

    this.masterGain = null;
    this.pulseWaves = [];
    this.ch = [];
    this.lastTrig = [0, 0, 0, 0];
    this.lastWaveDirty = -1;

    // Hardware-accurate per-channel envelope/sweep/length shadows
    this.env = [
      { vol: 0, dir: 0, pace: 0, timer: 0, active: false, sweepPeriod: 0, sweepNeg: 0, sweepShift: 0, sweepTimer: 0, sweepFreq: 0 },
      { vol: 0, dir: 0, pace: 0, timer: 0, active: false },
      { active: false },
      { vol: 0, dir: 0, pace: 0, timer: 0, active: false, width7: false },
    ];

    this.noiseBuf15 = null;
    this.noiseBuf7 = null;
    this.victoryArrayBuf = null;
    this.victoryBuf = null;

    this.tickAccum = 0;
    this.lastSoundId = 0;
    this.lastBgmId = 0;
    this.playHistory = [];
    this.delayedSfx = [];
    this._timerId = null;
    this._lastClockMs = 0;
    this._hidden = typeof document !== "undefined" ? document.hidden : false;

    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", () => this._onVisibilityChange());
    }
  }

  _onVisibilityChange() {
    this._hidden = document.hidden;
    if (!this.ctx || !this.masterGain) return;
    const now = this.ctx.currentTime;
    if (this._hidden) {
      // Smoothly silence and suspend AudioContext when backgrounded to prevent 1Hz RAF distortion!
      this.masterGain.gain.cancelScheduledValues(now);
      this.masterGain.gain.setTargetAtTime(0, now, 0.015);
      setTimeout(() => {
        if (this._hidden && this.ctx && this.ctx.state === "running") {
          this.ctx.suspend().catch(() => {});
        }
      }, 60);
    } else {
      this._lastClockMs = performance.now();
      this.tickAccum = 0;
      if (this.ctx.state === "suspended" && this.unlocked) {
        this.ctx.resume().catch(() => {});
      }
      this.masterGain.gain.cancelScheduledValues(now);
      this.masterGain.gain.setTargetAtTime(this.muted ? 0 : 0.22, now, 0.02);
    }
  }

  startClock() {
    if (this._timerId !== null) return;
    this._lastClockMs = performance.now();
    // Dedicated 64 Hz drift-compensated timer prevents RAF jitter/unfocused-window audio stutter!
    this._timerId = setInterval(() => {
      if (this._hidden || !this.wasm) {
        this._lastClockMs = performance.now();
        this.tickAccum = 0;
        return;
      }
      const now = performance.now();
      const dt = Math.min(0.05, Math.max(0, (now - this._lastClockMs) / 1000));
      this._lastClockMs = now;
      this.step(dt);
    }, 15);
  }

  attachWasm(wasmExports, apuPtr) {
    this.wasm = wasmExports;
    this.apuPtr = apuPtr;
  }

  async loadVictoryWav(url) {
    try {
      const res = await fetch(url);
      if (res.ok) this.victoryArrayBuf = await res.arrayBuffer();
    } catch {
      // Optional PCM sample
    }
  }

  unlock() {
    if (!this.ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      this.ctx = new AC();
      this._buildGraph();
    }
    if (this.ctx.state === "suspended") {
      this.ctx.resume().catch(() => {});
    }
    this.unlocked = true;
  }

  _buildGraph() {
    const ctx = this.ctx;
    this.masterGain = ctx.createGain();
    this.masterGain.gain.value = (this.muted || this._hidden) ? 0 : 0.22;
    // Soft limiter prevents any 4-channel sum clipping or distortion
    const comp = ctx.createDynamicsCompressor();
    comp.threshold.value = -10;
    comp.knee.value = 12;
    comp.ratio.value = 6;
    comp.attack.value = 0.003;
    comp.release.value = 0.08;
    this.masterGain.connect(comp);
    comp.connect(ctx.destination);

    this.pulseWaves = DUTY_RATIOS.map((d) => makePulseWave(ctx, d));
    this.noiseBuf15 = makeLfsrBuffer(ctx, false);
    this.noiseBuf7  = makeLfsrBuffer(ctx, true);

    // CH1 & CH2: Pulse oscillators
    for (let i = 0; i < 2; i++) {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      const pan = ctx.createStereoPanner ? ctx.createStereoPanner() : null;
      osc.setPeriodicWave(this.pulseWaves[2]);
      osc.frequency.value = 440;
      gain.gain.value = 0;
      osc.connect(gain);
      if (pan) { gain.connect(pan); pan.connect(this.masterGain); }
      else { gain.connect(this.masterGain); }
      osc.start();
      this.ch[i] = { osc, gain, pan, duty: 2 };
    }

    // CH3: Wave RAM oscillator
    {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      const pan = ctx.createStereoPanner ? ctx.createStereoPanner() : null;
      osc.type = "triangle";
      osc.frequency.value = 220;
      gain.gain.value = 0;
      osc.connect(gain);
      if (pan) { gain.connect(pan); pan.connect(this.masterGain); }
      else { gain.connect(this.masterGain); }
      osc.start();
      this.ch[2] = { osc, gain, pan };
    }

    // CH4: LFSR Noise channel (2 looping sources: 15-bit & 7-bit, gated cleanly)
    {
      const gain = ctx.createGain();
      const pan = ctx.createStereoPanner ? ctx.createStereoPanner() : null;
      gain.gain.value = 0;
      if (pan) { gain.connect(pan); pan.connect(this.masterGain); }
      else { gain.connect(this.masterGain); }

      const src15 = ctx.createBufferSource();
      src15.buffer = this.noiseBuf15;
      src15.loop = true;
      const g15 = ctx.createGain();
      g15.gain.value = 1;
      src15.connect(g15);
      g15.connect(gain);
      src15.start();

      const src7 = ctx.createBufferSource();
      src7.buffer = this.noiseBuf7;
      src7.loop = true;
      const g7 = ctx.createGain();
      g7.gain.value = 0;
      src7.connect(g7);
      g7.connect(gain);
      src7.start();

      this.ch[3] = { src15, src7, g15, g7, gain, pan };
    }

    this.ready = true;
  }

  setMuted(flag) {
    this.muted = !!flag;
    if (this.masterGain && this.ctx) {
      this.masterGain.gain.setTargetAtTime(this.muted ? 0 : 0.22, this.ctx.currentTime, 0.01);
    }
  }

  play(soundId) {
    if (!this.wasm) return;
    const id = soundId & 0xFF;
    this.lastSoundId = id;
    if (id >= 0x0F && id <= 0x26) this.lastBgmId = id;
    if (id === SND.STOP_ALL || id === SND.STOP_BGM) this.lastBgmId = 0;
    this.playHistory.unshift(id);
    if (this.playHistory.length > 24) this.playHistory.pop();
    this.wasm.wasm_sound_play(id);
  }

  playDelayed(soundId, ticks64Hz) {
    this.delayedSfx.push({ id: soundId & 0xFF, ticks: Math.max(1, ticks64Hz | 0) });
  }

  fadeOut(rate = 4) {
    if (!this.wasm) return;
    this.wasm.wasm_sound_fade_out(rate & 0xFF);
  }

  playPlayerHit(dmg) {
    if (dmg === 0) this.play(SND.SFX_PLAYER_HIT_0);
    else if (dmg < 5) this.play(SND.SFX_ATTACK);
    else if (dmg < 12) this.play(SND.SFX_PLAYER_HIT_MD);
    else this.play(SND.SFX_PLAYER_HIT_LG);
  }

  playMonsterHit(dmg) {
    if (dmg === 0xFF) this.play(SND.SFX_PLAYER_POISON);
    else if (dmg === 0) this.play(SND.SFX_MON_HIT_0);
    else if (dmg < 6) this.play(SND.SFX_MON_HIT_SM);
    else if (dmg < 12) this.play(SND.SFX_MON_HIT_MD);
    else this.play(SND.SFX_MON_HIT_LG);
  }

  playLowHp(hp) {
    if (hp === 1) this.play(SND.SFX_LOW_HP_1);
    else if (hp === 2) this.play(SND.SFX_LOW_HP_2);
    else if (hp === 3) this.play(SND.SFX_LOW_HP_3);
  }

  selectDungeonBgm(snap, resume = false) {
    if (snap.quest_complete) return resume ? SND.BGM_EXIT_DOOR_RES : SND.BGM_EXIT_DOOR;
    if (snap.is_dark_floor) return resume ? SND.BGM_DARK_FLOOR_RES : SND.BGM_DARK_FLOOR;
    const t = snap.theme_id & 3;
    return resume ? DUNGEON_BGM_RESUME[t] : DUNGEON_BGM_START[t];
  }

  playDungeonBgm(snap, resume = false) {
    if (snap.bgm_muted) {
      this.play(SND.STOP_BGM);
    } else {
      this.play(this.selectDungeonBgm(snap, resume));
    }
  }

  async playVictoryVoice() {
    if (this.muted) return;
    this.unlock();
    if (!this.ctx || !this.victoryArrayBuf) return;
    try {
      if (!this.victoryBuf) {
        this.victoryBuf = await this.ctx.decodeAudioData(this.victoryArrayBuf.slice(0));
      }
      const src = this.ctx.createBufferSource();
      src.buffer = this.victoryBuf;
      const g = this.ctx.createGain();
      g.gain.value = 0.28;
      src.connect(g);
      g.connect(this.ctx.destination);
      src.start();
    } catch {
      // Ignore decode failure
    }
  }

  /* Called once per animation frame with delta seconds (dt). Runs exact 64 Hz ticks. */
  step(dtSec) {
    if (!this.wasm) return;
    const clampedDt = Math.min(dtSec, 0.064);
    this.tickAccum += clampedDt * 64.0;
    let ticks = Math.floor(this.tickAccum);
    if (ticks > 4) ticks = 4;
    this.tickAccum -= ticks;

    for (let t = 0; t < ticks; t++) {
      // Process delayed SFX queue
      for (let i = this.delayedSfx.length - 1; i >= 0; i--) {
        this.delayedSfx[i].ticks--;
        if (this.delayedSfx[i].ticks <= 0) {
          const item = this.delayedSfx.splice(i, 1)[0];
          this.play(item.id);
        }
      }
      this.wasm.wasm_sound_tick_64hz();
      this._stepHardwareTick();
    }
    if (ticks > 0 && this.ready && !this.muted) {
      this._syncToWebAudio();
    }
  }

  _stepHardwareTick() {
    const mem = new Uint8Array(this.wasm.memory.buffer);
    const apu = mem.subarray(this.apuPtr, this.apuPtr + 64);

    // Check channel triggers (apu[40..43])
    for (let ch = 0; ch < 4; ch++) {
      const trig = apu[40 + ch];
      if (trig !== this.lastTrig[ch]) {
        this.lastTrig[ch] = trig;
        const regBase = ch * 5;
        const nr2 = apu[regBase + 2];
        if (ch === 2) {
          this.env[2].active = (apu[10] & 0x80) !== 0;
        } else {
          const e = this.env[ch];
          e.vol = (nr2 >> 4) & 0x0F;
          e.dir = (nr2 >> 3) & 1;
          e.pace = nr2 & 0x07;
          e.timer = e.pace;
          e.active = (nr2 & 0xF8) !== 0;
          if (ch === 0) {
            const nr10 = apu[0];
            e.sweepPeriod = (nr10 >> 4) & 7;
            e.sweepNeg = (nr10 >> 3) & 1;
            e.sweepShift = nr10 & 7;
            e.sweepTimer = e.sweepPeriod || 8;
            e.sweepFreq = apu[3] | ((apu[4] & 7) << 8);
          }
        }
      }
    }

    // Check DAC disables + step 64 Hz hardware volume envelopes
    for (const ch of [0, 1, 3]) {
      const nr2 = apu[ch * 5 + 2];
      const e = this.env[ch];
      if ((nr2 & 0xF8) === 0) {
        e.active = false;
        e.vol = 0;
      } else if (e.active) {
        // Konami's driver often updates NRx2 directly without retriggering for software envelopes!
        if ((nr2 & 7) === 0) {
          e.vol = (nr2 >> 4) & 0x0F;
        } else if (e.pace > 0) {
          e.timer--;
          if (e.timer <= 0) {
            e.timer = e.pace;
            if (e.dir) { if (e.vol < 15) e.vol++; }
            else { if (e.vol > 0) e.vol--; }
          }
        }
      }
    }

    // CH1 hardware sweep (approximate 128 Hz -> 2 steps per 64 Hz tick)
    const e0 = this.env[0];
    if (e0.active && e0.sweepPeriod > 0 && e0.sweepShift > 0) {
      e0.sweepTimer -= 2;
      if (e0.sweepTimer <= 0) {
        e0.sweepTimer = e0.sweepPeriod;
        const delta = e0.sweepFreq >> e0.sweepShift;
        const nextF = e0.sweepNeg ? (e0.sweepFreq - delta) : (e0.sweepFreq + delta);
        if (nextF > 2047 || nextF < 0) {
          e0.active = false;
        } else {
          e0.sweepFreq = nextF;
        }
      }
    }
  }

  _panValue(nr51, ch) {
    const r = (nr51 & (1 << ch)) !== 0;
    const l = (nr51 & (1 << (ch + 4))) !== 0;
    if (l && r) return 0;
    if (l) return -0.45;
    if (r) return 0.45;
    return 0;
  }

  _panMute(nr51, ch) {
    return ((nr51 & ((1 << ch) | (1 << (ch + 4)))) === 0);
  }

  _syncToWebAudio() {
    const mem = new Uint8Array(this.wasm.memory.buffer);
    const apu = mem.subarray(this.apuPtr, this.apuPtr + 64);
    const now = this.ctx.currentTime;
    const nr51 = apu[21];
    const nr52 = apu[22];

    if ((nr52 & 0x80) === 0) {
      for (let i = 0; i < 4; i++) this.ch[i].gain.gain.setTargetAtTime(0, now, 0.004);
      return;
    }

    // CH1 & CH2 Pulse
    for (let i = 0; i < 2; i++) {
      const base = i * 5;
      const e = this.env[i];
      const node = this.ch[i];
      const duty = (apu[base + 1] >> 6) & 3;
      if (duty !== node.duty) {
        node.duty = duty;
        node.osc.setPeriodicWave(this.pulseWaves[duty]);
      }
      const rawPeriod = apu[base + 3] | ((apu[base + 4] & 7) << 8);
      const period = (i === 0 && e.sweepPeriod > 0 && e.sweepShift > 0) ? e.sweepFreq : rawPeriod;
      const freq = 131072 / Math.max(1, 2048 - period);
      if (freq >= 20 && freq <= 18000) {
        node.osc.frequency.setTargetAtTime(freq, now, 0.003);
      }
      const vol = (!e.active || this._panMute(nr51, i)) ? 0 : (e.vol / 15.0) * 0.28;
      node.gain.gain.setTargetAtTime(vol, now, 0.004);
      if (node.pan) node.pan.pan.setTargetAtTime(this._panValue(nr51, i), now, 0.006);
    }

    // CH3 Wave RAM
    {
      const node = this.ch[2];
      const waveDirty = apu[44];
      if (waveDirty !== this.lastWaveDirty) {
        this.lastWaveDirty = waveDirty;
        const pw = makeWaveRamPeriodicWave(this.ctx, apu.subarray(24, 40));
        node.osc.setPeriodicWave(pw);
      }
      const dacOn = (apu[10] & 0x80) !== 0;
      const levelCode = (apu[12] >> 5) & 3;
      const levelMap = [0, 1.0, 0.5, 0.25];
      const period = apu[13] | ((apu[14] & 7) << 8);
      const freq = 65536 / Math.max(1, 2048 - period);
      if (freq >= 20 && freq <= 18000) {
        node.osc.frequency.setTargetAtTime(freq, now, 0.003);
      }
      const vol = (!dacOn || levelCode === 0 || this._panMute(nr51, 2)) ? 0 : levelMap[levelCode] * 0.34;
      node.gain.gain.setTargetAtTime(vol, now, 0.004);
      if (node.pan) node.pan.pan.setTargetAtTime(this._panValue(nr51, 2), now, 0.006);
    }

    // CH4 Noise LFSR
    {
      const node = this.ch[3];
      const e = this.env[3];
      const nr43 = apu[18];
      const shift = (nr43 >> 4) & 0x0F;
      const width7 = (nr43 & 0x08) !== 0;
      const rCode = nr43 & 0x07;
      const divisor = rCode === 0 ? 0.5 : rCode;
      const clockHz = 524288 / divisor / Math.pow(2, shift + 1);
      const rate = Math.max(0.02, Math.min(8.0, clockHz / 44100));
      node.src15.playbackRate.setTargetAtTime(rate, now, 0.003);
      node.src7.playbackRate.setTargetAtTime(rate, now, 0.003);
      node.g15.gain.setValueAtTime(width7 ? 0 : 1, now);
      node.g7.gain.setValueAtTime(width7 ? 1 : 0, now);
      const vol = (!e.active || this._panMute(nr51, 3)) ? 0 : (e.vol / 15.0) * 0.24;
      node.gain.gain.setTargetAtTime(vol, now, 0.004);
      if (node.pan) node.pan.pan.setTargetAtTime(this._panValue(nr51, 3), now, 0.006);
    }
  }

  getDebugState() {
    if (!this.wasm) return null;
    const mem = new Uint8Array(this.wasm.memory.buffer);
    const apu = mem.subarray(this.apuPtr, this.apuPtr + 64);
    return {
      unlocked: this.unlocked,
      muted: this.muted,
      lastSoundId: this.lastSoundId,
      lastBgmId: this.lastBgmId,
      playHistory: this.playHistory.slice(0, 10),
      activeChannels: [
        this.env[0].active && this.env[0].vol > 0,
        this.env[1].active && this.env[1].vol > 0,
        (apu[10] & 0x80) !== 0 && ((apu[12] >> 5) & 3) !== 0,
        this.env[3].active && this.env[3].vol > 0,
      ],
      triggers: [apu[40], apu[41], apu[42], apu[43]],
    };
  }
}
