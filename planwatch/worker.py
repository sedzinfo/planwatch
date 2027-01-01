"""A thread for the work that takes seconds, such as a scan, so that the window never stops for it."""

import queue
import threading


class Worker(threading.Thread):
    """Does jobs one after the other. What they return waits in a queue until the window takes it."""

    def __init__(self):
        super().__init__(daemon=True, name="planwatch worker")
        self.jobs = queue.SimpleQueue()
        self.results = queue.SimpleQueue()
        self.stopped = threading.Event()

    def add(self, name, function, *arguments):
        """Adds a job: a function with its arguments, and the name under which its result comes back."""
        self.jobs.put((name, function, arguments))

    def add_apart(self, name, function, *arguments):
        """Does a job at once, next to the others and in a thread of its own, as it has nothing to do with them."""
        threading.Thread(target=self.do_job, args=(name, function, arguments), daemon=True).start()

    def do_job(self, name, function, arguments):
        """Does a job, and keeps what it returns or its error."""
        try:
            result, error = function(*arguments), None
        except Exception as problem:
            # The window says it, and the next scan can go well.
            result, error = None, problem
        self.results.put((name, result, error))

    def run(self):
        """Does the jobs until stop()."""
        while True:
            name, function, arguments = self.jobs.get()
            if self.stopped.is_set():
                return
            self.do_job(name, function, arguments)

    def take(self):
        """Returns the results that are there, as (name, result, error)."""
        taken = []
        while True:
            try:
                taken.append(self.results.get_nowait())
            except queue.Empty:
                return taken

    def wait(self, seconds):
        """Waits, but not any longer once the app closes. Jobs use it in place of time.sleep()."""
        self.stopped.wait(seconds)

    def stop(self):
        """Ends the thread after the job that it is at."""
        self.stopped.set()
        self.jobs.put(("stop", None, ()))
