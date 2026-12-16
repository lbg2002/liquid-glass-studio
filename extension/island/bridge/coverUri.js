// Only local absolute file URIs, with no CSS delimiters or remote authority.
// St image decode bounds still require actual compositor validation.
export function safeCoverUri(value){
    if(typeof value!=='string'||value.length>4096||!value.startsWith('file:///')||
        /[\x00-\x20\x7f"'\x5c()?#]/.test(value)||/%(?![0-9a-f]{2})/i.test(value))return null;
    // Percent-encoded controls are not a valid image path.
    if(/%(?:0[0-9a-f]|1[0-9a-f]|7f)/i.test(value))return null;
    return value;
}
