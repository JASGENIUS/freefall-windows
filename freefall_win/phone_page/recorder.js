// Runs beside the page and hands it the microphone's samples, in pieces of about a twentieth of a second.

class Recorder extends AudioWorkletProcessor {
  constructor() {
    super();
    this.kept = [];
    this.length = 0;
  }

  process([input]) {
    if (input?.[0]) {
      this.kept.push(input[0].slice());
      this.length += input[0].length;
      if (this.length >= sampleRate / 20) {
        this.port.postMessage(this.kept);
        this.kept = [];
        this.length = 0;
      }
    }
    return true;
  }
}

registerProcessor("recorder", Recorder);
