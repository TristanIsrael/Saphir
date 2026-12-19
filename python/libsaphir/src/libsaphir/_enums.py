from enum import Enum


class FileStatus(Enum):
    (
        FileStatusUndefined,
        GettingFile,
        FileAvailableInRepository,
        FileAnalysing,
        FileAnalysisError,
        FileClean,
        FileInfected,
        FileCopyError,
        FileCopySuccess,
    ) = range(9)

    # Batch analysis lifecycle (ADR-0020): fingerprinting in progress,
    # fingerprinting failed, and per-lot analysis request sent. Appended
    # consecutively after the legacy members (append-only contract).
    FileFingerprinting = 9
    FileFingerprintError = 10
    FileAnalysisRequested = 11
