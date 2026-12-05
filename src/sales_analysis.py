"""Keep the original imports and direct script invocation available."""

if __package__:
    from salessystem.sales_analysis import (
        calculate_results,
        display_report,
        main,
        read_csv,
        validate_csv,
    )
else:
    from salessystem.sales_analysis import (
        calculate_results,
        display_report,
        main,
        read_csv,
        validate_csv,
    )

__all__ = ["calculate_results", "display_report", "main", "read_csv", "validate_csv"]

if __name__ == "__main__":
    raise SystemExit(main())
