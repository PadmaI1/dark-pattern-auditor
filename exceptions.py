class AuditError(Exception):

    def __init__(self, stage, message):

        self.stage = stage
        self.message = message

        super().__init__(
            f"Audit failed during {stage}: {message}"
        )

        