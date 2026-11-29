// Turns the browser's microphone (usually 44.1/48 kHz float) into 16 kHz 16-bit PCM in 100 ms chunks,
// the format Gemini Live expects. Runs on the audio thread.
class MicProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;
    this.pos = 0;
    this.out = new Int16Array(1600);
    this.n = 0;
    this.last = 0;
  }

  process(inputs) {
    const input = inputs[0] && inputs[0][0];
    if (!input) return true;
    // Linear-interpolation resampling to 16 kHz. Index -1 is the last sample of the previous block.
    const at = (k) => (k < 0 ? this.last : input[k]);
    while (this.pos < input.length - 1) {
      const i = Math.floor(this.pos);
      const f = this.pos - i;
      const s = at(i) * (1 - f) + at(i + 1) * f;
      this.out[this.n++] = Math.max(-32768, Math.min(32767, Math.round(s * 32767)));
      if (this.n === this.out.length) {
        this.port.postMessage(this.out.buffer, [this.out.buffer]);
        this.out = new Int16Array(1600);
        this.n = 0;
      }
      this.pos += this.ratio;
    }
    this.last = input[input.length - 1];
    this.pos -= input.length;
    return true;
  }
}

registerProcessor("mic-processor", MicProcessor);
