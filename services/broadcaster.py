import json
import queue
import threading


class AuctionBroadcaster:
    def __init__(self):
        self._listeners = {}
        self._lock = threading.Lock()

    def subscribe(self, auction_id):
        """Creates a bounded queue for an SSE client subscribed to `auction_id`."""
        q = queue.Queue(maxsize=64)
        with self._lock:
            self._listeners.setdefault(auction_id, []).append(q)
        return q

    def unsubscribe(self, auction_id, q):
        """Removes a client's queue cleanly when their connection disconnects."""
        with self._lock:
            queues = self._listeners.get(auction_id)
            if queues:
                try:
                    queues.remove(q)
                except ValueError:
                    pass
                if not queues:
                    del self._listeners[auction_id]

    def broadcast_bid(self, auction_id, event_data):
        """Pushes an event to all active subscribers; drops oldest if a slow consumer fills."""
        message = json.dumps(event_data)
        with self._lock:
            queues = list(self._listeners.get(auction_id, []))

        for q in queues:
            try:
                q.put_nowait(message)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(message)
                except Exception:
                    pass


broadcaster = AuctionBroadcaster()
