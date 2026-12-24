"""Download pinned ONNX models used by the creative image lab."""
from hashlib import sha256
from pathlib import Path
from urllib.request import Request, urlopen
import os


MODELS = (
    (
        'u2netp.onnx',
        'https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx',
        '309C8469258DDA742793DCE0EBEA8E6DD393174F89934733ECC8B14C76F4DDD8',
    ),
    (
        'super-resolution-10.onnx',
        'https://huggingface.co/onnxmodelzoo/super-resolution-10/resolve/395472c4b6b92f788357237983d83fd913cfe7e3/super-resolution-10.onnx',
        '85F36FF88CC504A24AF5E0602148BC56A8AA09A58ECA8C0DA2756F3E8186035E',
    ),
)


def main():
    model_dir = Path(os.environ.get('VBW_AI_MODEL_DIR', '/app/models'))
    model_dir.mkdir(parents=True, exist_ok=True)
    for name, url, expected_hash in MODELS:
        destination = model_dir / name
        if destination.is_file() and sha256(destination.read_bytes()).hexdigest().upper() == expected_hash:
            print(f'{name}: verified existing model')
            continue
        digest = sha256()
        temporary = destination.with_suffix(destination.suffix + '.download')
        try:
            request = Request(url, headers={'User-Agent': 'ViewByWorld-model-installer/1.0'})
            with urlopen(request, timeout=120) as response, temporary.open('wb') as output:
                while chunk := response.read(1024 * 1024):
                    digest.update(chunk)
                    output.write(chunk)
            if digest.hexdigest().upper() != expected_hash:
                raise RuntimeError(f'SHA-256 check failed for {name}; refusing to install it')
            temporary.replace(destination)
            print(f'{name}: downloaded and verified')
        finally:
            temporary.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
