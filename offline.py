import logging
import queue
import threading


class ArgosEngine:
    def __init__(self, data):
        from ctranslate2 import Translator
        from pysbd import Segmenter
        from sentencepiece import SentencePieceProcessor

        self.segmenter = Segmenter(language="en", clean=False)
        self.tokens = SentencePieceProcessor(model_proto=(data / "sentencepiece.model").read_bytes())
        self.translator = Translator(str(data / "model"), device="cpu", inter_threads=1)

    def translate(self, text):
        paragraphs = []
        for paragraph in text.splitlines():
            sentences = self.segmenter.segment(paragraph)
            if not sentences:
                paragraphs.append("")
                continue
            tokens = [self.tokens.encode(sentence, out_type=str) for sentence in sentences]
            hypotheses = self.translator.translate_batch(
                tokens, replace_unknowns=True, max_batch_size=32, batch_type="tokens",
                beam_size=4, num_hypotheses=1, length_penalty=0.2,
            )
            combined = [piece for result in hypotheses for piece in result.hypotheses[0]]
            translated = self.tokens.decode_pieces(combined).replace("▁", " ").replace("_", " ")
            paragraphs.append(translated.lstrip(" "))
        return "\n".join(paragraphs).strip()


class TranslationWorker:
    def __init__(self, model_dir):
        self.model_dir = model_dir
        self.requests = queue.Queue()
        self.results = queue.Queue()
        self.thread = None

    def submit(self, token, content, saved):
        self.requests.put((token, content, saved))
        if self.thread is None:
            self.thread = threading.Thread(target=self.run, daemon=True)
            self.thread.start()

    def run(self):
        engine = None
        while True:
            token, content, saved = self.requests.get()
            try:
                if engine is None:
                    engine = ArgosEngine(self.model_dir)
                result = engine.translate(content)
            except Exception:
                logging.exception("Argos 离线翻译失败")
                result = ""
            self.results.put((token, result, saved))
