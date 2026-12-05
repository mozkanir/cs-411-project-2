"""Encryption at rest and masking helpers: NFR-PRV-01, NFR-PRV-03."""

from sqlalchemy import Column, Integer, MetaData, Table, select, text

from app.platform.privacy import EncryptedString, mask


def test_nfr_prv_01_encrypted_column_stores_ciphertext_and_reads_plain_value(client, engine):
    table = Table("secret_test", MetaData(), Column("id", Integer, primary_key=True),
                  Column("iban", EncryptedString(200)))
    table.create(engine)

    with engine.begin() as conn:
        conn.execute(table.insert().values(id=1, iban="TR330006100519786457841326"))
        raw = conn.execute(text("SELECT iban FROM secret_test")).scalar()
        decrypted = conn.execute(select(table.c.iban)).scalar()

    assert "TR33" not in raw  # the database file never contains the plain value
    assert decrypted == "TR330006100519786457841326"


def test_nfr_prv_03_mask_shows_only_last_four_characters():
    assert mask("TR33 0006 1005 1978") == "••••••••••••1978"
    assert mask("12345678901") == "•••••••8901"
    assert mask("123") == "•••"
    assert mask(None) is None
