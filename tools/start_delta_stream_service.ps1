$root = Split-Path -Parent $PSScriptRoot
Start-Process -FilePath "cmd.exe" `
  -ArgumentList "/c", "python -m trading_ai.delta_stream_service" `
  -WorkingDirectory $root `
  -WindowStyle Hidden
