/* ZAP manifest for OxygenOS 11.1.2.2's Enchilada a630_zap.elf (layout from prepare_alpha096_zap_preflight.py). */
/* ZAP MBN SHA-256: e08cc351435812ae2e4fcdeaef4371f36a000e97f0cd598745b2fc615d94f057 */
/* Reserved region from Enchilada DTB: 0x8c415000 + 0x2000. */
#ifndef HAKIOS_A630_ALPHA096_MANIFEST_INC
#define HAKIOS_A630_ALPHA096_MANIFEST_INC
#define A630_A096_MBN_SIZE                 14256u
#define A630_A096_MBN_SHA256               "e08cc351435812ae2e4fcdeaef4371f36a000e97f0cd598745b2fc615d94f057"
#define A630_A096_ELF_MACHINE              164u
#define A630_A096_ELF_ENTRY                0x00005000u
#define A630_A096_PHNUM                    3u
#define A630_A096_METADATA_HEADER_BYTES    148u
#define A630_A096_HASH_PHDR_INDEX          1u
#define A630_A096_HASH_OFFSET              0x1000u
#define A630_A096_HASH_PADDR               0x6000u
#define A630_A096_HASH_FILE_BYTES          0x1988u
#define A630_A096_HASH_MEMORY_BYTES        0x2000u
#define A630_A096_HASH_ALIGNMENT           0x1000u
#define A630_A096_HASH_FLAGS               0x02200000u
#define A630_A096_METADATA_BYTES           6684u
#define A630_A096_LOAD_COUNT               1u
#define A630_A096_LOAD_PHDR_INDEX          2u
#define A630_A096_LOAD_OFFSET              0x3000u
#define A630_A096_LOAD_VADDR               0x5000u
#define A630_A096_LOAD_PADDR               0x5000u
#define A630_A096_LOAD_FILE_BYTES           0x7b0u
#define A630_A096_LOAD_MEMORY_BYTES         0x7b0u
#define A630_A096_LOAD_FLAGS                0x08000007u
#define A630_A096_LOAD_ALIGNMENT            0x100000u
#define A630_A096_LOAD_MIN_ADDRESS          0x5000u
#define A630_A096_LOAD_MAX_ALIGNED          0x6000u
#define A630_A096_LOAD_SPAN                 0x1000u
#define A630_A096_LOAD_RELOCATABLE          1u
#define A630_A096_RELOC_OFFSET              0x0u
#define A630_A096_RESERVED_PA               0x8c415000ull
#define A630_A096_RESERVED_SIZE             0x2000ull
#endif /* HAKIOS_A630_ALPHA096_MANIFEST_INC */
