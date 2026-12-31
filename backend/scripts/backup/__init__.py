"""MIP PostgreSQL Backup, Verification, Restore & Dry-Run Retention Tooling.

All tools in this package fail closed on missing/ambiguous identity, never read
implicit shared/runtime URLs, never put passwords on CLI arguments, and never
target protected or shared PostgreSQL databases for unsafe operations.
"""
