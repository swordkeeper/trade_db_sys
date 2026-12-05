"""领域异常类型。"""


class DomainError(Exception):
    """所有领域错误的基类。"""


class ValidationError(DomainError):
    """输入或数据不符合业务规则。"""


class DataSourceError(DomainError):
    """外部数据源获取失败。"""


class PersistenceError(DomainError):
    """持久化操作失败。"""
