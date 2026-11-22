class AppError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


class DatabaseError(AppError):
    def __init__(self):
        super().__init__(503, "database_unavailable", "Database is temporarily unavailable")
