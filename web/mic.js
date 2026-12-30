// Forward mono PCM from the browser's audio input. All acoustic analysis runs on the local server.
class Input extends AudioWorkletProcessor {
  constructor(){
    super()
    this.buffer=new Float32Array(960)
    this.n=0
  }
  process(inputs){
    const channel=inputs[0][0]
    if(channel) for(const v of channel){
      this.buffer[this.n++]=v
      if(this.n===960){
        this.port.postMessage(this.buffer.buffer,[this.buffer.buffer])
        this.buffer=new Float32Array(960)
        this.n=0
      }
    }
    return true
  }
}
registerProcessor('input',Input)
