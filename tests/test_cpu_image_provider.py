from core.providers.local_image_provider import prefer_bfloat16


def test_bfloat16_requires_hardware():
    assert not prefer_bfloat16("flags : avx2 avx512f")
    assert prefer_bfloat16("flags : avx2 avx512_bf16")
    assert prefer_bfloat16("flags : amx_bf16")
    assert not prefer_bfloat16("flags : avx512_bf16", "fp32")
    assert not prefer_bfloat16("")
