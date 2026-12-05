#include <expat.h>
#include <stdint.h>

XML_Bool XML_SetHashSalt16Bytes(XML_Parser parser, const uint8_t salt[16]) {
    (void)salt;
    return XML_SetHashSalt(parser, 0);
}
