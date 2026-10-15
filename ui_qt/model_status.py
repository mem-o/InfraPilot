"""Read-only pinned local model file verification, separate from real inference.

Called explicitly on a worker. This does not prepare a directory, write a ready
marker, download, import a heavyweight model runtime, or make an API request.
"""
from pathlib import Path


def inspect_local_models(model_root):
    from tools.prepare_mas_models import PINNED_MODELS, verify_ready

    root = Path(model_root) if model_root is not None else None
    models = []
    for role, spec in zip(('embedding', 'reranker'), PINNED_MODELS):
        row = {'role': role, 'model_id': spec['model_id'], 'revision': spec['revision'],
               'license': spec['license'], 'status': 'not_configured', 'reason': '',
               'signature': ''}
        if root is not None:
            try:
                manifest = verify_ready(root / spec['model_id'].split('/')[-1], spec)
                row.update(status='files_verified', signature=manifest['signature'])
            except (OSError, ValueError) as exc:
                row.update(status='unavailable', reason=f'{type(exc).__name__}: {exc}')
        models.append(row)
    verified = sum(row['status'] == 'files_verified' for row in models)
    if root is None:
        status = 'not_configured'
        summary = '未配置本地模型目录；检索将如实报告 BM25 降级或实际模式。'
    elif verified == len(models):
        status = 'files_verified'
        summary = '嵌入 / 重排模型文件校验通过；推理尚未验证，请以实际检索诊断为准。'
    elif verified:
        status = 'partial'
        summary = '部分本地模型文件不可用；检索可能降级，请查看逐项原因和实际检索诊断。'
    else:
        status = 'unavailable'
        summary = '本地模型文件不可用；检索可能降级为 BM25，未下载或修复任何文件。'
    return {'status': status, 'models': models, 'summary': summary,
            'inference_verified': False, 'scope': 'read_only_pinned_file_verification'}
