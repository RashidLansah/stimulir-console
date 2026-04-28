#!/usr/bin/env python3

import argparse
import io
import json
import pickle
import shutil
from pathlib import Path

import torch
from safetensors.torch import save_file


SCHEMA_VERSION = 1
CHECKPOINT_KIND = "hybrie_qwen3_d2l"


class _CompatUnpickler(pickle.Unpickler):
    """Best-effort unpickler for legacy doc-to-lora config objects.

    Older checkpoints reference ctx_to_lora Python classes that are not
    available in the packaged Stimulir desktop runtime. For conversion we only
    need their attribute payloads, so unknown classes can be restored as empty
    dynamic shells whose __dict__ is then populated by pickle.
    """

    @staticmethod
    def _placeholder_type(name: str):
        class CompatPlaceholder:
            def __init__(self, *args, **kwargs):
                self._compat_args = args
                self._compat_kwargs = kwargs

            def __setstate__(self, state):
                if isinstance(state, dict):
                    self.__dict__.update(state)
                else:
                    self._compat_state = state

            def __repr__(self):
                return f"<CompatPlaceholder {name}>"

        CompatPlaceholder.__name__ = name
        return CompatPlaceholder

    def find_class(self, module, name):  # noqa: D401 - pickle override
        try:
            return super().find_class(module, name)
        except (AttributeError, ImportError, ModuleNotFoundError):
            return self._placeholder_type(name)


class _CompatPickleModule:
    Unpickler = _CompatUnpickler
    HIGHEST_PROTOCOL = pickle.HIGHEST_PROTOCOL

    @staticmethod
    def load(file, **kwargs):
        return _CompatUnpickler(file, **kwargs).load()

    @staticmethod
    def loads(data, **kwargs):
        return _CompatUnpickler(io.BytesIO(data), **kwargs).load()

    dump = staticmethod(pickle.dump)
    dumps = staticmethod(pickle.dumps)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Convert a legacy doc-to-lora PyTorch checkpoint into the native "
            "HybrIE adapter checkpoint format."
        )
    )
    parser.add_argument(
        "--checkpoint",
        required=True,
        help="Path to pytorch_model.bin from the legacy doc-to-lora checkpoint.",
    )
    parser.add_argument(
        "--output",
        required=True,
        help="Output directory for metadata.json and model.safetensors.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace an existing output directory if it already exists.",
    )
    return parser.parse_args()


def require(value, label: str):
    if value is None:
        raise SystemExit(f"missing required checkpoint field: {label}")
    return value


def tensor_count(value) -> int:
    if hasattr(value, "numel"):
        return int(value.numel())
    return 0


def main() -> None:
    args = parse_args()
    checkpoint_path = Path(args.checkpoint).expanduser().resolve()
    output_dir = Path(args.output).expanduser().resolve()

    if not checkpoint_path.exists():
        raise SystemExit(f"checkpoint does not exist: {checkpoint_path}")

    if output_dir.exists():
        if not args.overwrite:
            raise SystemExit(
                f"output directory already exists: {output_dir} (use --overwrite to replace it)"
            )
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    checkpoint = torch.load(
        checkpoint_path,
        map_location="cpu",
        weights_only=False,
        pickle_module=_CompatPickleModule,
    )

    state = checkpoint.get("state_dict", checkpoint)
    hypernet = require(checkpoint.get("hypernet_config"), "hypernet_config")
    ctx_encoder = require(checkpoint.get("ctx_encoder_args"), "ctx_encoder_args")
    aggregator = require(hypernet.aggregator_config, "hypernet_config.aggregator_config")
    lora_config = require(hypernet.lora_config, "hypernet_config.lora_config")
    base_model_name = require(
        checkpoint.get("base_model_name_or_path") or lora_config.base_model_name_or_path,
        "base_model_name_or_path",
    )

    if len(lora_config.target_modules) != 1 or "down_proj" not in lora_config.target_modules:
        raise SystemExit(
            f"expected target_modules={{'down_proj'}}, got {lora_config.target_modules!r}"
        )

    feature_inputs, feature_outputs = hypernet.feature_sizes
    if "down_proj" not in feature_inputs or "down_proj" not in feature_outputs:
        raise SystemExit("feature_sizes must include down_proj in/out dimensions")

    metadata = {
        "schema_version": SCHEMA_VERSION,
        "checkpoint_kind": CHECKPOINT_KIND,
        "base_model_name_or_path": base_model_name,
        "num_layers": int(aggregator.num_layers),
        "hidden_size": int(hypernet.base_hidden_size),
        "latent_size": int(hypernet.latent_size),
        "target_modules": sorted(str(module) for module in lora_config.target_modules),
        "feature_sizes": {
            "down_proj": {
                "in": int(feature_inputs["down_proj"]),
                "out": int(feature_outputs["down_proj"]),
            }
        },
        "lora_rank": int(lora_config.r),
        "lora_alpha": float(lora_config.lora_alpha),
        "lora_dropout": float(lora_config.lora_dropout),
        "ctx_encoder_type": str(ctx_encoder.ctx_encoder_type),
        "per_rank_gen": bool(hypernet.per_rank_gen),
        "per_layer_processing": bool(hypernet.per_layer_processing),
        "num_pre_head_layers": int(hypernet.num_pre_head_layers),
        "aggregator": {
            "type": str(aggregator.aggregator_type),
            "n_latent_queries": int(aggregator.n_latent_queries),
            "num_blocks": int(aggregator.num_blocks),
            "num_self_attn_per_block": int(aggregator.num_self_attn_per_block),
            "shared_weights": bool(aggregator.shared_weights),
            "layer_to_layer_ctx_encoder": bool(aggregator.layer_to_layer_ctx_encoder),
        },
    }

    tensor_state = {}
    for key, value in state.items():
        if torch.is_tensor(value):
            tensor_state[key] = value.detach().cpu().contiguous()

    if not tensor_state:
        raise SystemExit("legacy checkpoint did not contain any tensors")

    metadata_path = output_dir / "metadata.json"
    model_path = output_dir / "model.safetensors"

    metadata_path.write_text(json.dumps(metadata, indent=2) + "\n")
    save_file(tensor_state, str(model_path))

    print(
        json.dumps(
            {
                "checkpoint": str(checkpoint_path),
                "output_dir": str(output_dir),
                "tensor_count": len(tensor_state),
                "parameter_count": sum(tensor_count(t) for t in tensor_state.values()),
                "metadata_path": str(metadata_path),
                "model_path": str(model_path),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
