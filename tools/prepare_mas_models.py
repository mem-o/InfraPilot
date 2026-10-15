"""Explicit fixed-revision model preparation. Runtime never downloads models.

Only official, inert tokenizer/configuration files and safetensors are allowed.
Non-LFS files are verified against Git blob SHA1 AND SHA256 when supplied;
LFS contents are verified against SHA256 (the Git blob is the LFS pointer).
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import urllib.request

PINNED_MODELS = [{'model_id': 'BAAI/bge-small-zh-v1.5',
  'revision': '7999e1d3359715c523056ef9478215996d62a620',
  'license': 'mit',
  'architecture': ['BertModel'],
  'embedding_dimension': 512,
  'tokenizer_max_length': 512,
  'allow_files': [{'name': 'README.md',
                   'bytes': 27670,
                   'git_blob_id': '20e39cd51a31d3afb1d003a9a4239f527530b1c0',
                   'upstream_lfs_sha256': None,
                   'local_sha256': 'c48a4eeea77f6b1d38b48ec1c5b8d4f86d5550cc43fa345a0db1b2ca1d082369',
                   'downloaded': True},
                  {'name': 'config.json',
                   'bytes': 776,
                   'git_blob_id': 'f79ec8dfc5812a1d5d7d2e69253eb9054be2246d',
                   'upstream_lfs_sha256': None,
                   'local_sha256': '3853a7979202c348751b753e36f579c41d8da7d36af617d3d907e1fc9b441f2a',
                   'downloaded': True},
                  {'name': 'model.safetensors',
                   'bytes': 95827648,
                   'git_blob_id': 'f0a3ffbd80eb817ece290d57976319a542d3ce00',
                   'upstream_lfs_sha256': '354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026',
                   'local_sha256': None,
                   'downloaded': False},
                  {'name': 'special_tokens_map.json',
                   'bytes': 125,
                   'git_blob_id': 'a8b3208c2884c4efb86e49300fdd3dc877220cdf',
                   'upstream_lfs_sha256': None,
                   'local_sha256': None,
                   'downloaded': False},
                  {'name': 'tokenizer.json',
                   'bytes': 439125,
                   'git_blob_id': 'cdb3043fc938fc918c06e66cf704c2ba58f88747',
                   'upstream_lfs_sha256': None,
                   'local_sha256': None,
                   'downloaded': False},
                  {'name': 'tokenizer_config.json',
                   'bytes': 367,
                   'git_blob_id': '3a59388f0fd1bd22dec2ce7902c1be8e1fb84107',
                   'upstream_lfs_sha256': None,
                   'local_sha256': 'e6f3b96db926a37d4039995fbf5ad17de158dfb8f6343d607e4dbaad18d75f5a',
                   'downloaded': True},
                  {'name': 'vocab.txt',
                   'bytes': 109540,
                   'git_blob_id': 'ca4f9781030019ab9b253c6dcb8c7878b6dc87a5',
                   'upstream_lfs_sha256': None,
                   'local_sha256': None,
                   'downloaded': False}]},
 {'model_id': 'BAAI/bge-reranker-base',
  'revision': '2cfc18c9415c912f9d8155881c133215df768a70',
  'license': 'mit',
  'architecture': ['XLMRobertaForSequenceClassification'],
  'embedding_dimension': None,
  'tokenizer_max_length': 512,
  'allow_files': [{'name': 'README.md',
                   'bytes': 34111,
                   'git_blob_id': '0b2caedc18bbbcf3270effb2e13f7ff06cdb8b16',
                   'upstream_lfs_sha256': None,
                   'local_sha256': 'b4223c8c1e95538f8c79168afc501f8b2da06c63221f013b79b28af78b59366d',
                   'downloaded': True},
                  {'name': 'config.json',
                   'bytes': 799,
                   'git_blob_id': 'ff248a5f7d76e27b10778b3c593c9fba1df4c448',
                   'upstream_lfs_sha256': None,
                   'local_sha256': '289adf7ada1eb6b4afa7589a48a032d45a076cf2e46dcdb3b4cabc33be14f708',
                   'downloaded': True},
                  {'name': 'model.safetensors',
                   'bytes': 1112206140,
                   'git_blob_id': '2602cf45b8859e9f240d6bd2e01e3d0b22d589c8',
                   'upstream_lfs_sha256': 'ced967c45fd1902eb92716c9ceeca7c95a936770ea9db611f5a841b926e33fbd',
                   'local_sha256': None,
                   'downloaded': False},
                  {'name': 'sentencepiece.bpe.model',
                   'bytes': 5069051,
                   'git_blob_id': '7a3f40a75f870bc1f21700cd414dc2acc431583c',
                   'upstream_lfs_sha256': 'cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865',
                   'local_sha256': None,
                   'downloaded': False},
                  {'name': 'special_tokens_map.json',
                   'bytes': 279,
                   'git_blob_id': '68171d1ff68b731a33d119708476692c094a466b',
                   'upstream_lfs_sha256': None,
                   'local_sha256': None,
                   'downloaded': False},
                  {'name': 'tokenizer.json',
                   'bytes': 17098107,
                   'git_blob_id': 'a128fc2756518dd55d7cad49e3b6663d01a07f95',
                   'upstream_lfs_sha256': '9eb652ac4e40cc093272bbbe0f55d521cf67570060227109b5cdc20945a4489e',
                   'local_sha256': None,
                   'downloaded': False},
                  {'name': 'tokenizer_config.json',
                   'bytes': 443,
                   'git_blob_id': '059214673d9d6d2ee319411e2ffec8c024b816d5',
                   'upstream_lfs_sha256': None,
                   'local_sha256': 'a1d6bc8734a6f635dc158508bef000f8e2e5a759c7d92f984b2c86e5ff53425b',
                   'downloaded': True}]}]


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def load_lock(path=None):
    """An external research lock may supply provenance, never alter the pins."""
    if path is None:
        return PINNED_MODELS
    supplied = json.loads(Path(path).read_text(encoding='utf-8'))['models']
    chosen = [m for m in supplied if m.get('recommended')]
    if len(chosen) != len(PINNED_MODELS):
        raise ValueError('Lock must contain exactly the two pinned recommended models')
    by_id = {m['model_id']: m for m in chosen}
    for pinned in PINNED_MODELS:
        candidate = by_id.get(pinned['model_id'], {})
        for field in ('revision', 'license', 'allow_files'):
            if candidate.get(field) != pinned[field]:
                raise ValueError(f'Unpinned model or file allowlist: {pinned["model_id"]}')
    return PINNED_MODELS


def verify_file(path, expected):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'Missing or symlinked model file: {path.name}')
    size = path.stat().st_size
    if size != expected['bytes']:
        raise ValueError(f'File size mismatch: {path.name}')
    sha = hashlib.sha256()
    blob = hashlib.sha1(b'blob ' + str(size).encode() + b'\0')
    with path.open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            sha.update(block)
            blob.update(block)
    digest = sha.hexdigest()
    lfs = expected.get('upstream_lfs_sha256')
    if lfs:
        if digest != lfs:
            raise ValueError(f'LFS SHA256 mismatch: {path.name}')
    elif blob.hexdigest() != expected['git_blob_id']:
        raise ValueError(f'Git blob SHA1 mismatch: {path.name}')
    if expected.get('local_sha256') and digest != expected['local_sha256']:
        raise ValueError(f'SHA256 mismatch: {path.name}')
    return {'name': path.name, 'bytes': size, 'sha256': digest,
            'git_blob_id': expected['git_blob_id'], 'upstream_lfs_sha256': lfs}


def verify_model_directory(directory, model):
    directory = Path(directory)
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError('Missing or symlinked model directory')
    allowed = {item['name'] for item in model['allow_files']} | {'ready.json'}
    if any(p.name not in allowed or not p.is_file() or p.is_symlink() for p in directory.iterdir()):
        raise ValueError('Model directory contains files outside the allowlist')
    files = [verify_file(directory / item['name'], item) for item in model['allow_files']]
    manifest = {'schema_version': 1, 'model_id': model['model_id'],
                'revision': model['revision'], 'license': model['license'],
                'license_url': 'https://github.com/FlagOpen/FlagEmbedding/blob/master/LICENSE',
                'files': files, 'trust_remote_code': False, 'use_safetensors': True}
    manifest['signature'] = hashlib.sha256(_canonical(manifest).encode()).hexdigest()
    return manifest


def _write_ready(directory, manifest):
    # The marker is the commit point. An interrupted write cannot be ready.
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=directory,
                                     prefix='.ready-', delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(_canonical(manifest))
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.replace(temporary, Path(directory) / 'ready.json')
    finally:
        temporary.unlink(missing_ok=True)


def verify_ready(directory, model):
    """Recompute pinned hashes, not just trust a caller-authored ready marker."""
    directory = Path(directory)
    marker = directory / 'ready.json'
    if marker.is_symlink() or not marker.is_file():
        raise ValueError('Model is not ready; run prepare_mas_models explicitly')
    expected = verify_model_directory(directory, model)
    if json.loads(marker.read_text(encoding='utf-8')) != expected:
        raise ValueError('Ready marker differs from pinned verified model files')
    return expected


def prepare(model_root, *, lock=None, verify_only=False):
    root = Path(model_root)
    root.mkdir(parents=True, exist_ok=True)
    if root.is_symlink():
        raise ValueError('Model root must not be a symlink')
    results = []
    for model in load_lock(lock):
        destination = root / model['model_id'].split('/')[-1]
        if verify_only:
            # No urllib invocation in this branch, including missing files.
            manifest = verify_model_directory(destination, model)
            _write_ready(destination, manifest)
        else:
            if (destination / 'ready.json').is_file():
                results.append(verify_ready(destination, model))
                continue
            if destination.exists():
                raise ValueError('Existing model directory: use --verify-only or move it aside')
            stage = Path(tempfile.mkdtemp(prefix='.model-stage-', dir=root))
            try:
                for item in model['allow_files']:
                    url = f'https://huggingface.co/{model["model_id"]}/resolve/{model["revision"]}/{item["name"]}'
                    request = urllib.request.Request(url, headers={'User-Agent': 'InfraPilot-model-preparation/1'})
                    with urllib.request.urlopen(request, timeout=120) as remote, (stage / item['name']).open('wb') as local:
                        shutil.copyfileobj(remote, local, length=1024 * 1024)
                    verify_file(stage / item['name'], item)
                manifest = verify_model_directory(stage, model)
                _write_ready(stage, manifest)
                os.rename(stage, destination)
            finally:
                if stage.exists():
                    shutil.rmtree(stage)
        results.append(manifest)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-root', type=Path, required=True)
    parser.add_argument('--lock', type=Path)
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    for item in prepare(args.model_root, lock=args.lock, verify_only=args.verify_only):
        print(json.dumps({'model_id': item['model_id'], 'revision': item['revision'],
                          'signature': item['signature'], 'ready': True}))


if __name__ == '__main__':
    main()
