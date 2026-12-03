#include <expat.h>
#include <stdint.h>
#include <stdio.h>

int main(void) {
    const uint8_t salt[16] = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15};
    XML_Parser parser = XML_ParserCreate(NULL);
    if (!parser) return 1;
    int null_parser = XML_SetHashSalt16Bytes(NULL, salt);
    int null_salt = XML_SetHashSalt16Bytes(parser, NULL);
    int before = XML_SetHashSalt16Bytes(parser, salt);
    enum XML_Status partial = XML_Parse(parser, "<root>", 6, XML_FALSE);
    int busy = XML_SetHashSalt16Bytes(parser, salt);
    enum XML_Status finish = XML_Parse(parser, "</root>", 7, XML_TRUE);
    int finished = XML_SetHashSalt16Bytes(parser, salt);
    printf("null_parser=%d null_salt=%d before=%d partial=%d busy=%d finish=%d finished=%d\n",
           null_parser, null_salt, before, partial, busy, finish, finished);
    XML_ParserFree(parser);
    return 0;
}
