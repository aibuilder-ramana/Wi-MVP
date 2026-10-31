import pytest

from wi_data_access.utils.testing import assert_disposable_database


@pytest.mark.parametrize("url", [
    "postgresql+asyncpg://postgres@127.0.0.1:54329/nudges_test",
    "postgresql://u:p@localhost:5432/scratch_db",
    "postgresql+asyncpg://u:p@db:5432/wi_tmp",
])
def test_throwaway_databases_are_allowed(url):
    assert_disposable_database(url)


@pytest.mark.parametrize("url", [
    "postgresql+asyncpg://u:p@localhost:5432/wi",                                   # looks like a real name
    "postgresql+asyncpg://u:p@localhost:5432/railway",
    "postgresql://postgres:p@roundhouse.proxy.rlwy.net:12345/test",                  # hosted, even if named "test"
    "postgresql://postgres:p@postgres.railway.internal:5432/wi_test",
    "postgresql://u:p@mydb.abc.us-east-1.rds.amazonaws.com:5432/test",
    "postgresql://u:p@localhost:5432/",                                              # no database name
])
def test_anything_that_could_be_real_is_refused(url):
    with pytest.raises(RuntimeError):
        assert_disposable_database(url)
