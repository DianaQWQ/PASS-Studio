"""Explicit positional selectors for custom table adapters; no numeric processing."""
import re
from app.proteomics import PipelineError


def resolve_column(headers, chosen):
    match = re.fullmatch(r'@col:(\d+):(.*)', str(chosen), re.S)
    if match:
        index = int(match[1]) - 1
        if 0 <= index < len(headers) and headers[index] == match[2]:
            return index
        raise PipelineError('已保存的列位置／表头已失效，原选择保留，请重新绑定：' + str(chosen))
    if chosen in headers and headers.count(chosen) == 1:
        return headers.index(chosen)
    raise PipelineError('列缺失或重复列名，原选择保留，请按位置重新绑定：' + str(chosen))
