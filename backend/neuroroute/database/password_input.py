"""Validate masked NR-024 password input without connecting to PostgreSQL."""

import os


PASSWORD_VARIABLE = "NR024_RESET_DATABASE_PASSWORD"


def input_categories(password: str) -> tuple[str, ...]:
    if not password:
        return ("EMPTY_INPUT",)

    categories = []
    if password[0].isspace() or password[-1].isspace():
        categories.append("EDGE_WHITESPACE")
    if password.splitlines() != [password]:
        categories.append("LINE_BREAK")
    return tuple(categories)


def take_validated_password() -> str:
    password = os.environ.pop(PASSWORD_VARIABLE, "")
    categories = input_categories(password)
    if categories:
        raise ValueError("\n".join(categories))
    return password


def main() -> int:
    try:
        take_validated_password()
    except ValueError as error:
        print(str(error))
        return 2
    print("VALID_INPUT")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
