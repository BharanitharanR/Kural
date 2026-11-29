import asyncio

from app.exotel_voice import AudioPacer


class FakeTime:
    def __init__(self):
        self.now = 0.0

    def clock(self):
        return self.now

    async def sleep(self, s):
        self.now += s


def test_pacer_never_runs_more_than_lead_ahead_and_clear_drops_queue():
    t = FakeTime()
    sent = []

    async def send(chunk):
        sent.append((t.now, len(chunk)))

    async def main():
        pacer = AudioPacer(send, lead_s=0.3, clock=t.clock, sleep=t.sleep)
        for _ in range(10):
            pacer.put(b"\0" * 3200)  # 0.2 s each, 2 s in total, all at once (like Gemini)
        task = asyncio.create_task(pacer.run())
        for _ in range(50):
            await asyncio.sleep(0)
        # Every chunk is sent no more than 0.3 s before the audio ahead of it has played.
        for i, (at, _) in enumerate(sent):
            assert i * 0.2 - at <= 0.3 + 1e-9
        assert len(sent) == 10
        # Caller interrupts while more is queued: the queue is dropped.
        for _ in range(5):
            pacer.put(b"\0" * 3200)
        assert pacer.clear() == 5
        task.cancel()

    asyncio.run(main())
