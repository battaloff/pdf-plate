"""Процессы, которые рисуют страницы: окно в это время не ждёт. Задания берутся по одному, самое нужное первым."""
import multiprocessing as mp
import os
from PyQt6.QtCore import QObject, QTimer
import app as core

SIZE = max(1, min(4, (os.cpu_count() or 2) // 2))


class Slot:
    proc = conn = job = done = None

    def start(self):
        self.end()
        self.conn, child = mp.Pipe()
        self.proc = mp.Process(target=core.painter, args=(child,), daemon=True)
        self.proc.start()
        child.close()

    def alive(self):
        return self.proc is not None and self.proc.is_alive()

    def end(self):
        if self.proc is not None:
            self.proc.terminate()
            self.proc.join(3)
            self.conn.close()
        self.proc = self.conn = self.job = self.done = None


class Pool(QObject):
    def __init__(self, win, *ask):
        """ask: функции, по очереди. Каждая отдаёт (задание, что сделать с ответом) или None, если рисовать нечего."""
        super().__init__(win)
        self.ask, self.slots = ask, [Slot() for _ in range(SIZE)]
        self.tick = QTimer(self, interval=8)
        self.tick.timeout.connect(self.check)

    def busy(self):
        return sum(s.job is not None for s in self.slots)

    def kick(self):
        """Раздать задания свободным процессам. Сначала тем, что уже запущены."""
        for s in sorted((s for s in self.slots if s.job is None), key=lambda s: not s.alive()):
            job = next((j for f in self.ask if (j := f())), None)
            if job is None: break
            if not s.alive(): s.start()
            s.job, s.done = job
            try: s.conn.send(s.job)
            except OSError: pass                      # процесс упал: check это увидит
        if self.busy(): self.tick.start()
        else: self.tick.stop()

    def check(self):
        for s in self.slots:
            if s.job is None: continue
            try:
                if not s.conn.poll():
                    if s.alive(): continue
                    raise EOFError
                r, done = s.conn.recv(), s.done
            except (EOFError, OSError):               # страница уронила процесс: пропускаем её, процесс будет новый
                r, done = None, s.done
                s.end()
            s.job = s.done = None
            if done: done(r)
        self.kick()

    def release(self):
        """Файл сейчас закроют: дорисовать начатое, ответ не нужен, файл отпустить."""
        for s in self.slots:
            if s.conn is None: continue
            s.done = None
            try: s.conn.send(None)
            except OSError: s.end()

    def end(self):
        self.tick.stop()
        for s in self.slots: s.end()
