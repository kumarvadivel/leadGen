FROM postgres:16-alpine
COPY backup-on-stop.sh /usr/local/bin/backup-on-stop.sh
RUN chmod +x /usr/local/bin/backup-on-stop.sh
ENTRYPOINT ["backup-on-stop.sh"]
CMD ["postgres"]
