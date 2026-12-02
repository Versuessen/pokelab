# find the nvm node and link it where non-interactive shells can see it
NODE="$(ls -d $HOME/.nvm/versions/node/*/bin/node 2>/dev/null | sort -V | tail -1)"
if [ -n "$NODE" ]; then
  sudo ln -sf "$NODE" /usr/local/bin/node
  sudo ln -sf "$(dirname "$NODE")/npm" /usr/local/bin/npm
  echo "linked $NODE -> /usr/local/bin/node"
else
  echo "no nvm node found; install one: sudo apt install nodejs"
fi
