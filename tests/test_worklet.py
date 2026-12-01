"""The test page's microphone processing keeps the signal level (needs node)."""
import shutil
import subprocess
from pathlib import Path

import pytest

WORKLET = Path(__file__).resolve().parent.parent / "web" / "worklet.js"
SCRIPT = """
const fs = require("fs"), vm = require("vm");
const rate = Number(process.argv[2]), out = [];
let Processor;
vm.runInNewContext(fs.readFileSync(process.argv[1], "utf8"), {
  sampleRate: rate, Int16Array, Math,
  AudioWorkletProcessor: class { constructor() { this.port = { postMessage: (b) => out.push(...new Int16Array(b)) }; } },
  registerProcessor: (_name, c) => { Processor = c; },
});
const p = new Processor();
for (let i = 0; i < Math.ceil(rate / 128); i++) p.process([[new Float32Array(128).fill(0.5)]]);
console.log(out.length, Math.min(...out), Math.max(...out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
@pytest.mark.parametrize("rate", [16000, 44100, 48000, 96000])
def test_a_constant_signal_keeps_its_level_at_every_microphone_rate(rate):
    run = subprocess.run(["node", "-e", SCRIPT, str(WORKLET), str(rate)], capture_output=True, text=True, check=True)
    samples, low, high = (int(x) for x in run.stdout.split())
    assert 15000 <= samples <= 16640                      # about one second at 16 kHz, in whole chunks
    assert low == high == int(0.5 * 0x7FFF)
