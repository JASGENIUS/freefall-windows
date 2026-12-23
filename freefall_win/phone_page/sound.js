// Turns what the phone's microphone gives into what the speech model on the PC reads: 16-bit samples, 16,000 a second.

export const RATE = 16000;
const WIDTH = 16; // how many samples to each side one new sample is made from, at the slower of the two rates

const divisor = (a, b) => (b ? divisor(b, a % b) : a);

export function joined(pieces) {
  const all = new Float32Array(pieces.reduce((sum, piece) => sum + piece.length, 0));
  let at = 0;
  for (const piece of pieces) {
    all.set(piece, at);
    at += piece.length;
  }
  return all;
}

// The weights for a new sample that lies `offset` (0 to 1) behind an old one. Tones the new rate cannot hold are
// taken out here, or they would come back as others.
function weights(offset, half, cut) {
  const made = new Float32Array(2 * half + 1);
  let sum = 0;
  for (let k = -half; k <= half; k++) {
    const x = k - offset;
    const wave = x === 0 ? cut : Math.sin(Math.PI * cut * x) / (Math.PI * x);
    const fade = Math.abs(x) > half ? 0 : 0.5 + 0.5 * Math.cos((Math.PI * x) / half);
    made[k + half] = wave * fade;
    sum += made[k + half];
  }
  return made.map((weight) => weight / sum);
}

export function to16k(samples, rate) {
  const shared = divisor(rate, RATE);
  const steps = RATE / shared;
  const stride = rate / shared;
  const slower = Math.max(1, rate / RATE);
  const half = Math.ceil(WIDTH * slower);
  const tables = Array.from({ length: steps }, (_, n) => weights(((n * stride) % steps) / steps, half, 0.92 / slower));
  const made = new Int16Array(Math.floor((samples.length * steps) / stride));
  for (let n = 0; n < made.length; n++) {
    const middle = Math.floor((n * stride) / steps);
    const table = tables[n % steps];
    let sum = 0;
    for (let k = Math.max(-half, -middle); k <= half && middle + k < samples.length; k++) {
      sum += samples[middle + k] * table[k + half];
    }
    made[n] = Math.max(-32768, Math.min(32767, Math.round(sum * 32767)));
  }
  return made;
}

export function loudness(samples) {
  let sum = 0;
  for (const sample of samples) sum += sample * sample;
  return Math.sqrt(sum / (samples.length || 1));
}
