import unittest

from vid2summary.summarizer import retry_call


class SummarizerRetryTests(unittest.TestCase):
    def test_retry_call_retries_transient_errors_then_returns_value(self):
        attempts = {"count": 0}

        def flaky():
            attempts["count"] += 1
            if attempts["count"] < 3:
                raise TimeoutError("temporary")
            return "summary"

        result = retry_call(flaky, attempts=3, initial_delay=0)

        self.assertEqual(result, "summary")
        self.assertEqual(attempts["count"], 3)

    def test_retry_call_does_not_retry_non_transient_errors(self):
        attempts = {"count": 0}

        def invalid_request():
            attempts["count"] += 1
            raise ValueError("bad request")

        with self.assertRaises(ValueError):
            retry_call(invalid_request, attempts=3, initial_delay=0)

        self.assertEqual(attempts["count"], 1)


if __name__ == "__main__":
    unittest.main()
