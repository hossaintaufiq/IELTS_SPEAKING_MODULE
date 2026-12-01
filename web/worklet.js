// Converts microphone audio to 16 kHz, 40 ms chunks
class MicProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;
    this.pos = 0;
    this.sum = 0;
    this.count = 0;
    this.buf = [];
  }
  process(inputs) {
    const ch = inputs[0][0];
    if (!ch) return true;
    // average and downsample
    for (let i = 0; i < ch.length; i++) {
      this.pos += 1;
      this.sum += ch[i];
      this.count += 1;
      if (this.pos >= this.ratio) {
        this.buf.push(this.sum / this.count);  // average of the samples taken
        this.sum = 0; this.count = 0; this.pos -= this.ratio;
      }
    }
    while (this.buf.length >= 640) {  // 640 samples = 40 ms
      const out = new Int16Array(640);
      for (let i = 0; i < 640; i++) {
        const s = Math.max(-1, Math.min(1, this.buf[i]));
        out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
      }
      this.buf.splice(0, 640);
      this.port.postMessage(out.buffer, [out.buffer]);
    }
    return true;
  }
}
registerProcessor("mic-processor", MicProcessor);
