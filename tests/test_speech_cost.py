"""Listening all day must not cost a processor core: how the speech model is loaded."""

import inspect
import os
import sys
from unittest.mock import MagicMock

import pytest

from freefall.audio import local_speech

PARAKEET = "parakeet:v3"


class Options:
    def __init__(self):
        self.entries = {}

    def add_session_config_entry(self, key, value):
        self.entries[key] = value


def test_no_thread_waits_by_running_and_only_the_encoder_has_several(monkeypatch):
    ort, asr = MagicMock(SessionOptions=Options), MagicMock()
    for name, module in (("numpy", MagicMock()), ("onnx_asr", asr), ("onnxruntime", ort)):
        monkeypatch.setitem(sys.modules, name, module)
    model = local_speech.Model(PARAKEET)

    given = asr.load_model.call_args.kwargs
    encoder, others = given["asr_config"]["sess_options"], given["sess_options"]
    (decoder, for_decoder), _ = ort.InferenceSession.call_args
    assert encoder.intra_op_num_threads == min(local_speech.THREADS, os.cpu_count())
    assert others.intra_op_num_threads == for_decoder.intra_op_num_threads == 1
    for options in (encoder, others, for_decoder):
        assert options.entries["session.intra_op.allow_spinning"] == "0" and options.enable_cpu_mem_arena is False
    assert given["preprocessor_config"] == {"use_numpy_preprocessors": False}
    assert decoder.endswith(f"decoder_joint-model.{local_speech.MODELS[PARAKEET].variant}.onnx")
    assert model.asr.asr._decoder_joint is ort.InferenceSession.return_value


def test_the_decoder_is_still_where_it_gets_replaced():
    nemo = pytest.importorskip("onnx_asr.models.nemo")
    assert "self._decoder_joint = create_onnx_session(" in inspect.getsource(nemo.NemoConformerRnnt.__init__)
