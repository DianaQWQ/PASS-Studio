"""Build-only adaptation for pywebview 6.2.1 with Microsoft's .NET 8 runtime.

Replace its private .NET Framework folder-dialog reflection with the public
FolderBrowserDialog API. ProMS PASS always requests a single directory.
The original pywebview license remains distributed with the package.
"""
from pathlib import Path

REPLACEMENT='''class OpenFolderDialog:
    # ProMS PASS portable: public .NET 8 API, no private Framework reflection.
    @classmethod
    def show(cls, parent=None, initialDirectory=None, allow_multiple=False, title=None):
        if allow_multiple:
            raise ValueError('This portable adapter supports one directory per selection.')
        dialog = WinForms.FolderBrowserDialog()
        dialog.AutoUpgradeEnabled = True
        if initialDirectory:
            dialog.InitialDirectory = initialDirectory
        if title:
            dialog.Description = title
            dialog.UseDescriptionForTitle = True
        try:
            result = dialog.ShowDialog(parent) if parent else dialog.ShowDialog()
            return (str(dialog.SelectedPath),) if result == WinForms.DialogResult.OK else None
        finally:
            dialog.Dispose()


'''
def apply(library: Path):
    file=library/'platforms/winforms.py';source=file.read_text(encoding='utf-8')
    if '# ProMS PASS portable: public .NET 8 API' in source:return
    start=source.index('class OpenFolderDialog:');end=source.index('_main_window_created = Event()',start)
    if 'System.Windows.Forms.FileDialogNative+IFileDialog' not in source[start:end]:raise RuntimeError('Unexpected pywebview folder-dialog implementation')
    file.write_text(source[:start]+REPLACEMENT+source[end:],encoding='utf-8')
