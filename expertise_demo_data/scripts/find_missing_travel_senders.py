import asyncio
import uuid

from wi_super_root.query.structured import compute_people_result

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")

EXPECTED = {
    'Aarav Evans', 'Benjamin Li', 'Carlos Gonzalez', 'Carmen Perez', 'Carmen Ramirez',
    'Charlotte Harris', 'Chloe Lewis', 'Deepa Kumar', 'Deepa Patel', 'Elena Davis',
    'Emily Perez', 'Fatima Morgan', 'Gabriel Zhang', 'Grace Adams', 'Isabella Phillips',
    'Jack Baker', 'James Kim', 'James Li', 'James Young', 'Jasmine Chen', 'Jayden Miller',
    'Jennifer Thompson', 'Jin Green', 'Jin Zhang', 'Kavya Moore', 'Kavya Patel',
    'Kavya Thomas', 'Lucia Chen', 'Luis Young', 'Michael Kumar', 'Naomi Campbell',
    'Naomi Gupta', 'Naomi Martin', 'Nora Lewis', 'Olivia Adams', 'Rafael Hall',
    'Riya Wright', 'Robert Hill', 'Robert Young', 'Samuel Turner', 'Sofia Wright',
    'Sophia White',
}


async def main():
    result = await compute_people_result(USER_ID, ["travel"], False, source="email")
    found = set(result["names"])
    print(f"Structured query found {len(found)} people")
    print("\nMissing from structured result (in expected, not found):")
    for name in sorted(EXPECTED - found):
        print(" ", name)
    print("\nExtra in structured result (found, not in expected):")
    for name in sorted(found - EXPECTED):
        print(" ", name)


asyncio.run(main())
