#include <expat.h>
#include <stdio.h>

#pragma weak XML_ResumeParser

static XML_Parser parser;
static enum XML_Status stopped;

static void start(void *unused, const XML_Char *name, const XML_Char **attributes) {
    (void)unused;
    (void)name;
    (void)attributes;
    stopped = XML_StopParser(parser, XML_TRUE);
}

int main(void) {
    parser = XML_ParserCreate(NULL);
    if (!parser) return 1;
    XML_SetStartElementHandler(parser, start);
    enum XML_Status parsed = XML_Parse(parser, "<root/>", 7, XML_TRUE);
    printf("stop=%d parse=%d error=%d resume_export=%d\n",
           stopped, parsed, XML_GetErrorCode(parser), XML_ResumeParser != NULL);
    if (parsed == XML_STATUS_SUSPENDED && XML_ResumeParser) {
        XML_SetStartElementHandler(parser, NULL);
        printf("resume=%d\n", XML_ResumeParser(parser));
    }
    XML_ParserFree(parser);
    return 0;
}
