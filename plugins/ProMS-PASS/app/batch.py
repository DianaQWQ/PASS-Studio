"""Open the rebuilt batch workspace in the current desktop interface."""


def main():
    from app.desktop import launch
    launch(['--page', 'batch'])


if __name__ == '__main__':
    main()
