"""Only a few sentences are turned into speech at the same moment (GPU memory)."""
import asyncio

import numpy as np

import worker.tts as tts


def test_only_four_sentences_are_generated_at_once():
    running, most = [0], [0]

    class Model:
        async def create_stream(self, text, **kwargs):
            running[0] += 1
            most[0] = max(most[0], running[0])
            await asyncio.sleep(0.05)
            running[0] -= 1
            yield np.zeros(240, dtype=np.float32), 24000

    class Resampler:
        async def resample(self, audio, source, target):
            return audio

    async def nothing(*args):
        pass

    async def speak():
        service = object.__new__(tts.ExamKokoroTTSService)
        service._kokoro, service._resampler = Model(), Resampler()
        service._settings = type("S", (), {"voice": "v", "language": "en"})()
        service._sample_rate = 24000
        service.start_tts_usage_metrics = service.stop_ttfb_metrics = nothing
        return [frame async for frame in service.run_tts("Hello.", "c")]

    async def go():
        return await asyncio.gather(*[speak() for _ in range(8)])

    results = asyncio.run(go())
    assert most[0] == 4 and all(len(frames) == 1 and type(frames[0]).__name__ == "TTSAudioRawFrame" for frames in results)
