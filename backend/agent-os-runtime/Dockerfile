FROM node:22-slim

WORKDIR /app

# Install npm dependencies
COPY package*.json ./
RUN npm ci

# Copy application code
COPY . .

# Expose the runtime port
EXPOSE 2478

# Run the app
CMD ["npm", "run", "dev"]
