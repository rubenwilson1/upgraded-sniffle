"""Private-to-the-chosen-path export of the same readable playlist snapshot."""
from html import escape
import os
from pathlib import Path
import re
import tempfile
import xml.etree.ElementTree as ET
import zipfile

from playlist_text import readable_entry, write_playlist_text

FORMATS=(('txt','Texto (*.txt)'),('pdf','PDF (*.pdf)'),('docx','Documento de Word (*.docx)'))
FILTER=';;'.join(label for _,label in FORMATS)
OFFICE='http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
REL='http://schemas.openxmlformats.org/package/2006/relationships'
CT='http://schemas.openxmlformats.org/package/2006/content-types'
W='http://schemas.openxmlformats.org/wordprocessingml/2006/main'


def resolve_destination(path, selected_filter):
    chosen=next((ext for ext,label in FORMATS if selected_filter==label),None)
    extension=Path(path).suffix.lower().removeprefix('.')
    known={ext for ext,_ in FORMATS}
    if chosen is None:
        chosen=extension if extension in known else 'txt'
    if extension==chosen:
        final=path
    elif extension in known:
        final=str(Path(path).with_suffix('.'+chosen))
    else:
        final=path+'.'+chosen
    return final,chosen


def _office_text(value):
    # XML 1.0 cannot store otherwise innocuous control characters in a title.
    return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]','',value)


def titles(entries):
    return [_office_text(f'{index}. {readable_entry(entry)}') for index,entry in enumerate(entries,1)]


def _pdf(path, heading, lines):
    from PySide6.QtCore import QMarginsF
    from PySide6.QtGui import QFont,QPageLayout,QPageSize,QPdfWriter,QTextDocument
    page=QPdfWriter(str(path));page.setTitle(heading)
    page.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    page.setPageMargins(QMarginsF(19,17,19,17),QPageLayout.Unit.Millimeter)
    doc=QTextDocument();doc.setDefaultFont(QFont('Sans Serif',11))
    body=''.join(f'<p style="margin:0 0 5pt 0">{escape(line)}</p>' for line in lines)
    doc.setHtml(f'<h1>{escape(heading)}</h1>{body}')
    doc.print_(page)
    # Finish the native file before replacing its destination (Windows locks it).
    del doc,page
    with open(path,'rb') as done:
        if done.read(5)!=b'%PDF-':
            raise OSError('No se pudo crear un PDF válido.')


def _docx(path, heading, lines):
    ET.register_namespace('w',W)
    w=lambda field:'{'+W+'}'+field
    root=ET.Element(w('document'));body=ET.SubElement(root,w('body'))
    for index,line in enumerate((heading,*lines)):
        para=ET.SubElement(body,w('p'))
        if index==0:
            ET.SubElement(ET.SubElement(para,w('pPr')),w('pStyle'),{w('val'):'Heading1'})
        ET.SubElement(ET.SubElement(para,w('r')),w('t')).text=line
    section=ET.SubElement(body,w('sectPr'))
    ET.SubElement(section,w('pgSz'),{w('w'):'11906',w('h'):'16838'})
    ET.SubElement(section,w('pgMar'),{w(edge):'1080' for edge in ('top','bottom','left','right')})
    styles=ET.Element(w('styles'))
    normal=ET.SubElement(styles,w('style'),{w('type'):'paragraph',w('default'):'1',w('styleId'):'Normal'})
    ET.SubElement(normal,w('name'),{w('val'):'Normal'})
    ET.SubElement(ET.SubElement(normal,w('pPr')),w('spacing'),{w('after'):'100'})
    ET.SubElement(ET.SubElement(normal,w('rPr')),w('sz'),{w('val'):'22'})
    title=ET.SubElement(styles,w('style'),{w('type'):'paragraph',w('styleId'):'Heading1'})
    ET.SubElement(title,w('name'),{w('val'):'heading 1'})
    ET.SubElement(title,w('basedOn'),{w('val'):'Normal'})
    prefs=ET.SubElement(title,w('pPr'));ET.SubElement(prefs,w('keepNext'));ET.SubElement(prefs,w('outlineLvl'),{w('val'):'0'})
    fonts=ET.SubElement(title,w('rPr'));ET.SubElement(fonts,w('b'));ET.SubElement(fonts,w('sz'),{w('val'):'34'})
    types=ET.Element('Types',xmlns=CT)
    ET.SubElement(types,'Default',Extension='rels',ContentType='application/vnd.openxmlformats-package.relationships+xml')
    ET.SubElement(types,'Default',Extension='xml',ContentType='application/xml')
    for file,kind in (('document','document.main'),('styles','styles')):
        ET.SubElement(types,'Override',PartName='/word/'+file+'.xml',ContentType='application/vnd.openxmlformats-officedocument.wordprocessingml.'+kind+'+xml')
    relations=ET.Element('Relationships',xmlns=REL)
    ET.SubElement(relations,'Relationship',Id='rId1',Type=OFFICE+'officeDocument',Target='word/document.xml')
    document_rels=ET.Element('Relationships',xmlns=REL)
    ET.SubElement(document_rels,'Relationship',Id='rId1',Type=OFFICE+'styles',Target='styles.xml')
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as bundle:
        for name,node in (('[Content_Types].xml',types),('_rels/.rels',relations),('word/document.xml',root),
                          ('word/styles.xml',styles),('word/_rels/document.xml.rels',document_rels)):
            bundle.writestr(name,ET.tostring(node,encoding='utf-8',xml_declaration=True))


def write_playlist(path, fmt, entries, name):
    if fmt=='txt':
        return write_playlist_text(path,entries)
    if fmt not in ('pdf','docx'):
        raise ValueError('Formato de lista desconocido.')
    destination=Path(path)
    fd,temp_path=tempfile.mkstemp(prefix='.srb-playlist-',suffix='.'+fmt,dir=destination.parent)
    os.close(fd)
    temp=Path(temp_path)
    try:
        heading=_office_text(f'Lista {name}')
        (_pdf if fmt=='pdf' else _docx)(temp,heading,titles(entries))
        os.replace(temp,destination)
    finally:
        temp.unlink(missing_ok=True)
