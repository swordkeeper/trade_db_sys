"""支持 python -m trade_db_sys 运行。"""

from .interfaces.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
